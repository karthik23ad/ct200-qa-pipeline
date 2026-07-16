"""
Calls Gemini to turn a selection's reconstructed text into 3-5 QA test
case ideas, as structured JSON.

Structured-output / failure-handling design (see APPROACH.md):
  - We ask the model for JSON only, with an explicit schema in the prompt.
  - We validate the response against a Pydantic model (schemas.TestCase).
  - If parsing/validation fails, we retry ONCE with a stricter follow-up
    message that includes the exact error and asks the model to fix it.
  - If it fails again, we do NOT crash the request or silently return
    nothing - we store a "generation_failed" record (so the failure
    itself is visible and queryable) and return that status to the
    caller. "It usually works" is not acceptable; a failed generation
    must be a first-class, retrievable outcome, not a swallowed error.
"""
import os
import json
import re
from pydantic import ValidationError
from app.schemas.schemas import TestCase

MODEL_NAME = "gemini-2.0-flash"

PROMPT_TEMPLATE = """You are a QA engineer for a regulated home medical device (a blood \
pressure monitor). Given the following section(s) of the device manual, propose 3 to 5 \
concrete, testable QA test case ideas that verify the described behavior.

Respond with ONLY a JSON array (no markdown fences, no prose before or after). Each \
element must be an object with exactly these fields:
  - "id": short string like "TC-01"
  - "description": one sentence describing what is being tested
  - "steps": array of short strings, the concrete steps to execute
  - "expected_result": one sentence describing the expected outcome

Manual section(s):
---
{content}
---

JSON array only:"""


def _extract_json_array(text: str):
    text = text.strip()
    text = re.sub(r"^```(json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()
    match = re.search(r"\[.*\]", text, re.DOTALL)
    if match:
        text = match.group(0)
    return json.loads(text)


def _call_gemini(prompt: str) -> str:
    from google import genai
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set")
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(model=MODEL_NAME, contents=prompt)
    return response.text


def _validate(raw_items, source_node_ids):
    """Validates and maps raw JSON items onto our TestCase schema,
    round-robin assigning source_node_id across the selection's nodes."""
    if not isinstance(raw_items, list) or not (3 <= len(raw_items) <= 5):
        raise ValueError(f"Expected a JSON array of 3-5 items, got: {type(raw_items)} len={len(raw_items) if isinstance(raw_items, list) else 'n/a'}")

    test_cases = []
    for i, item in enumerate(raw_items):
        node_id = source_node_ids[i % len(source_node_ids)]
        tc = TestCase(
            id=item.get("id", f"TC-{i+1:02d}"),
            description=item["description"],
            steps=item["steps"],
            expected_result=item["expected_result"],
            source_node_id=node_id,
        )
        test_cases.append(tc)
    return test_cases


def generate_test_cases(content: str, source_node_ids: list[int]):
    """
    Returns (status, test_cases_or_none, error_detail_or_none).
    status is "success" or "generation_failed".
    """
    prompt = PROMPT_TEMPLATE.format(content=content)

    for attempt in range(2):  # initial try + 1 retry
        try:
            raw_text = _call_gemini(prompt)
            raw_items = _extract_json_array(raw_text)
            test_cases = _validate(raw_items, source_node_ids)
            return "success", test_cases, None
        except (json.JSONDecodeError, ValueError, ValidationError, KeyError, TypeError) as e:
            if attempt == 0:
                prompt = (
                    PROMPT_TEMPLATE.format(content=content)
                    + f"\n\nYour previous response was invalid: {e}. "
                      f"Return ONLY a valid JSON array matching the schema exactly."
                )
                continue
            return "generation_failed", None, str(e)
        except Exception as e:
            # network / auth / provider errors - no point retrying immediately
            return "generation_failed", None, f"LLM call failed: {e}"

    return "generation_failed", None, "Unknown failure"
