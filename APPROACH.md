# Approach Document — CT-200 QA Pipeline

## 1. OCR / document parsing approach

I used **PyMuPDF** (`fitz`) for text + font metadata extraction and
**pdfplumber** for table detection, rather than a full OCR engine
(Tesseract etc.). The CT-200 manual is a digitally-generated PDF (real
text objects, not scanned images), so OCR would add noise and cost for
no benefit — the actual problem here is *document understanding*
(figuring out hierarchy from layout signals), not *character
recognition*. If a scanned/image-based version of the manual existed,
I'd run it through Tesseract first to get a text layer, then feed that
into the same hierarchy logic.

**How heading levels are detected:** I first ran a diagnostic script
(`diagnostic.py`) that dumps every text span's font size and bold flag.
This showed a clean signal in the CT-200 manual: title=20pt bold,
level-1 headings=16pt bold, level-2 headings=13pt bold, body=10pt
regular, table cells=9pt regular. The parser (`app/services/pdf_parser.py`)
classifies every line using these thresholds. This is a **document-specific
recipe**, not a generic PDF heuristic — a different manual with different
font choices would need the thresholds re-tuned, which is explicitly
in-scope per the assignment ("not a generic parser for every PDF").

## 2. Hierarchy reconstruction strategy

I extract a single reading-order stream per page: every text line (with
its Y-position) and every detected table (with its bounding box),
merged and sorted by `(page, y-position)`. I walk this stream once with
a stack:

- A heading pops the stack until it finds a shallower parent, then pushes
  itself — this naturally handles arbitrary nesting depth.
- Body text lines get appended to the current deepest open heading.
- A table item gets inserted as a **child node of the current deepest
  heading**, at the correct sequential position (not just "dumped
  somewhere on the page"), and its cell text is excluded from being
  double-counted as body text (see edge case #2 below).

This positional (Y-sorted) approach was a direct fix for a real bug I
hit — see the debugging section.

## 3. Structural inconsistencies / edge cases discovered

1. **Duplicate heading text at different tree locations.** Both
   "4. Maintenance" and "5. Technical Support" contain a subsection
   literally titled "Troubleshooting". A naive "match by heading text"
   parser would conflate these. My parser identifies nodes by tree
   **path**, not heading text alone, so both are kept as distinct nodes.
   Covered by `test_duplicate_heading_names_produce_distinct_nodes_with_correct_parents`.

2. **An unnumbered top-level section.** "Introduction" has no numeric
   prefix, unlike every other top-level heading ("1. Device Overview",
   etc). The parser classifies by font size/weight, not by presence of a
   number, so this isn't a special case in the parser — but it IS a
   special case in the **version matcher** (see below), since matching by
   numbering prefix doesn't apply here.

3. **A table split across a page break.** The Error Codes table has row
   E1 on page 1 and rows E2/E3 on page 2. pdfplumber's table finder
   reports these as two independent table objects — it does not
   automatically stitch them back into one logical table. I chose **not**
   to guess-merge them (a wrong merge could silently hide a genuine
   column-count mismatch between the two halves); instead both halves
   are kept as sibling table nodes ("Error Codes - Table (1)" / "(2)").
   This is a known, documented limitation, not a silent failure.

4. **Table cell text also appearing as loose body text.** Initially, my
   PyMuPDF extraction picked up every line of text on the page, including
   text inside table cells — so table content was being represented
   *twice*: once (correctly) as a table node, and once (incorrectly) as
   jumbled small-font "body text" merged into whatever heading was open.
   Fixed by excluding any text line whose bounding box falls inside a
   detected table's bounding box.

## 4. What the initial implementation failed to handle

My first version had two real bugs, both caught by manual inspection of
the printed tree (not by unit tests, since I hadn't written them yet at
that point):

- **The document title wrapped across two lines** ("CardioTrack CT-200
  Home Blood Pressure Monitor" / "Monitor"), both at the largest font
  size. My original "skip the first big-bold line" logic only skipped
  line one, so "Monitor" leaked through as a spurious level-1 heading
  with two tables incorrectly attached under it.
- **Tables were attached to "whatever heading was open when the first
  body text on that page was seen"**, a page-level heuristic. Since the
  device-spec table and part of the error-code table both live on page 1,
  and the first body text on page 1 is the subtitle line right after the
  (bugged) "Monitor" node, both tables got attached to the wrong parent.

## 5. How I identified those failures

Printed the flat node list (`heading | level | parent | is_table | path`)
for the v1 PDF and read it top to bottom by hand, comparing it against
what I could see in a rendered image of the PDF (`view` on a PNG export
of page 1). The mismatch was immediately visible: "Monitor" appearing as
a heading, and both page-1 tables nested under it instead of under
"1.2 Specifications" and "3.3 Error Codes" respectively.

## 6. What changes I made to improve extraction quality

Rewrote the extraction to build **one unified, position-sorted stream**
of headings/body/tables per page (by Y-coordinate) instead of two
separate passes (text via PyMuPDF, tables via a page-level pdfplumber
pass) reconciled by weak heuristics. This: (a) fixed both bugs above,
(b) made table placement exact rather than page-approximate, and (c) let
me exclude table-cell text from body extraction cleanly, since I now
have each table's bounding box available at the same point I'm deciding
whether a text line is body text.

---

## Data model

- `Document` — a named document (e.g. "CT-200 Manual").
- `DocumentVersion` — one ingested version of a document; `version_number`
  auto-increments per document.
- `Node` — one row per **(logical section, version)**. The same
  real-world section has a separate `Node` row in every version it
  appears in, all sharing one `logical_id` (a UUID). This is the crux of
  the versioning design: `logical_id` is stable across versions;
  `Node.id` (the primary key) is version-specific. `content_hash` =
  sha256(heading + body_text), truncated. `parent_id` links to another
  `Node.id` **within the same version** (self-referential tree).
- `Selection` / `SelectionNode` — a named set of `Node.id`s. Because
  `Node.id` is already version-specific, pinning a selection to `Node.id`s
  automatically pins it to a version — re-ingestion creates new `Node`
  rows and never touches old ones, so old selections keep resolving to
  the exact original text (verified by
  `test_old_selection_still_resolves_to_original_text_after_reingestion`).
- **Generations** (LLM output) live in TinyDB, not SQL — see justification
  below. Each record stores `source_node_hashes` (a snapshot of the
  content hash of every source node *at generation time*), which is what
  staleness detection compares against.

### Why TinyDB instead of MongoDB

The assignment allows "a well-justified JSON store." I chose TinyDB
because: this project has a single-process, low-concurrency access
pattern (no concurrent writers to worry about), and a JSON-document store
gives the same "schemaless document" semantics MongoDB would, with zero
infrastructure to run, explain, or debug live. **This would be the wrong
choice for production** — TinyDB has no real locking/transaction
guarantees, so concurrent writes from multiple requests could corrupt
data. If this were going to production, I'd swap in MongoDB (or Postgres
JSONB) at that point; the storage interface (`app/services/tinydb_store.py`)
is small and isolated specifically so that swap would be contained to one
file.

## Version-matching strategy and its known failure modes

Implemented in `app/services/version_matcher.py`. For each node in the
new version, walked top-down (parents resolved before children) so each
node's `parent_logical_id` is known before matching:

1. **Primary match:** same `parent_logical_id` + same `numbering_prefix`
   (e.g. both are "2.2" under the same parent section). This is what lets
   "2.2 Precautions" match "2.2 Usage Precautions" even though the heading
   text changed — the numbering is a stronger identity signal than the
   text for numbered sections.
2. **Fallback match:** same `parent_logical_id` + exact heading text match.
   This covers unnumbered headings like "Introduction", which have no
   numbering prefix to match on.
3. Anything left unmatched in the new version becomes a **new** logical
   node (fresh UUID). Anything left unmatched in the old version is
   reported as **removed** in ingestion stats.

**Known failure mode (by design, not accidental):** if a node's numbering
AND its heading text both change in the same edit (e.g. "2.2 Precautions"
renumbered to "2.3 Usage Notes"), neither the prefix match nor the
heading-text match succeeds, and the system cannot distinguish that from
an unrelated delete + insert. It will report the old node as removed and
the new one as new — which loses the "this is really an edit" relationship.
I chose not to add fuzzy text similarity (e.g. Levenshtein distance) to
paper over this, because a fuzzy match has its own false-positive risk
(confidently matching two genuinely different sections that happen to
have similar wording) — I'd rather have an honest "these look unrelated"
than a wrong "these are the same" for a regulated document.

## LLM prompt design + structured-output / retry strategy

The prompt (`app/services/llm_service.py`) asks Gemini for a JSON array
only (no markdown fences, no prose), with an explicit schema description,
given the reconstructed text of the selected nodes. Response handling:

1. Strip markdown code fences if present (Gemini often wraps JSON in
   ` ```json ` even when told not to — handled defensively rather than
   assuming compliance).
2. Parse as JSON, then validate against the `TestCase` Pydantic schema
   (checks required fields exist and the array has 3-5 items).
3. **On any parse/validation failure**, retry exactly once, with a
   follow-up prompt that includes the specific validation error and
   re-states the schema.
4. **If the retry also fails**, the request does not silently return
   nothing or crash uncaught — it stores a `generation_failed` record
   (status + error detail) in TinyDB and returns HTTP 502 with the
   generation ID, so the failure is itself a retrievable, debuggable
   artifact rather than a swallowed error. Verified by an end-to-end
   test with no API key configured (`GEMINI_API_KEY not set` propagates
   correctly through this whole path).

**Duplicate-submission policy:** resubmitting `/selections/{id}/generate`
for a selection that already has a **successful** generation returns the
existing one instead of calling the LLM again (idempotent by default).
Rationale: avoids burning API quota/cost on accidental double-submits,
and makes "submit twice" predictable rather than silently creating
duplicate, possibly-inconsistent test-case sets. A `force_new: true` flag
in the request body overrides this when a fresh generation is genuinely
wanted (e.g. after prompt changes).

## Staleness detection design and its limits

Each generation stores a snapshot: `{node_id: content_hash}` for every
node it was built from, captured at generation time. `/generations/{id}/staleness`
re-fetches the **latest** version's row for each of those nodes'
`logical_id`s and compares hashes. Any mismatch (or the node no longer
existing) marks that node — and the whole generation — as stale.

**Honest limitation, stated directly:** this is hash equality, nothing
more. A single-character typo fix in a warning paragraph and a changed
safety-critical pressure threshold both flip the exact same "stale" flag
with no distinction between them. For a regulated medical device, that's
a real gap — ideally a threshold/number change would be flagged with
higher urgency than a wording tweak. I did not build semantic diffing for
this (see decision log below on where I chose simplicity over
correctness) — the honest state is "stale" is a binary, content-level
signal, and a human still has to open the diff (`/nodes/{id}/diff`) to
judge how serious the change is.

---

## Decision log

**What's the one part of this system most likely to silently give wrong
results without erroring? How would you catch it?**
The version-matching heuristic. If a heading's numbering AND its text
both change in one edit, the matcher can't tell that apart from an
unrelated delete+insert (documented above) — it won't error, it'll just
quietly produce a "removed" + "new" pair instead of a "changed" pair, and
any generation built from the old node will report "deleted" staleness
instead of "stale," which is a materially different signal to a QA
engineer. I'd catch this by adding an ingestion-time report that flags
"same parent, adjacent order_index, both new+removed in one ingest" as
"possible unmatched rename — needs human review," rather than letting it
resolve silently either way.

**Where did you choose simplicity over correctness because of time, and
what would break first if this went to production as-is?**
Staleness is pure content-hash equality, not semantic diffing (see
above) — genuinely different-severity edits look identical to the
system. In production, the first thing to break would be trust in the
"stale" flag: if it fires on every trivial typo fix as often as it fires
on a real safety-threshold change, QA engineers will start ignoring it,
which defeats the entire point of having it. The fix would be a
diff-classification step (e.g. did a number change? did an entire
sentence get added/removed vs. reworded?) that assigns a severity, not
just a boolean.

**Name one input you did not handle, and what your system does when it
sees it.**
A PDF with a **third heading level** (e.g. "2.2.1 Sub-precaution") does
not exist in the CT-200 manual, so my font-size classifier only has two
heading buckets. If such a heading appeared, its font size would very
likely fall into the same bucket as body text (since I only defined
"level 1," "level 2," and "everything else") — it would silently become
body text attached to its nearest level-2 ancestor, not a structural
failure that raises an error, but a real loss of hierarchy information.
This is a genuine gap I'd flag rather than hide: I did not add
detection/warning for "a font size appeared that doesn't match any known
bucket," and in hindsight that's a cheap, valuable safety net I'd add
first with more time (log a warning + surface it in the ingest response
rather than staying silent).

## What I'd do differently with more time

1. Add the "unmatched-font-size" and "possible unmatched rename" warnings
   described above, surfaced in the ingest API response, not just logged.
2. Severity-aware staleness (numeric-value changes vs. wording changes)
   instead of flat hash equality.
3. Swap TinyDB for Postgres JSONB or real MongoDB before anything
   resembling production/concurrent use.
4. More adversarial unit tests against the version matcher specifically
   (e.g. simultaneous rename + renumber, section reordering within the
   same parent, a node moved to a different parent).
