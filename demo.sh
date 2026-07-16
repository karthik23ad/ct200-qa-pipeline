#!/usr/bin/env bash
# End-to-end demo: ingest v1 -> browse -> select -> generate -> ingest v2 ->
# confirm old selection still resolves to original text -> confirm the
# generation is now flagged stale.
#
# Requires the server running: uvicorn app.main:app --reload
# Requires GEMINI_API_KEY set in .env for the /generate step to succeed
# (everything else works without it).

set -e
BASE="http://localhost:8000"

echo "=== 1. Ingest v1 ==="
INGEST1=$(curl -s -X POST "$BASE/documents/ingest" \
  -F "document_name=CT-200 Manual" \
  -F "file=@data/ct200_manual.pdf")
echo "$INGEST1" | python3 -m json.tool
DOC_ID=$(echo "$INGEST1" | python3 -c "import sys,json; print(json.load(sys.stdin)['document_id'])")

echo -e "\n=== 2. List top-level sections (v1) ==="
curl -s "$BASE/documents/$DOC_ID/sections" | python3 -m json.tool

echo -e "\n=== 3. Get '2.2 Precautions' node id (walk into Safety Information) ==="
SAFETY_ID=$(curl -s "$BASE/documents/$DOC_ID/sections" | python3 -c "
import sys, json
sections = json.load(sys.stdin)
print([s['id'] for s in sections if 'Safety' in s['heading']][0])
")
PRECAUTIONS_ID=$(curl -s "$BASE/nodes/$SAFETY_ID" | python3 -c "
import sys, json
node = json.load(sys.stdin)
print([c['id'] for c in node['children'] if '2.2' in c['heading']][0])
")
echo "Precautions node id: $PRECAUTIONS_ID"

echo -e "\n=== 4. Create a selection pinned to v1's Precautions node ==="
SELECTION=$(curl -s -X POST "$BASE/selections" \
  -H "Content-Type: application/json" \
  -d "{\"name\": \"Precautions QA\", \"node_ids\": [$PRECAUTIONS_ID]}")
echo "$SELECTION" | python3 -m json.tool
SELECTION_ID=$(echo "$SELECTION" | python3 -c "import sys,json; print(json.load(sys.stdin)['id'])")

echo -e "\n=== 5. Generate test cases (requires GEMINI_API_KEY) ==="
GEN=$(curl -s -X POST "$BASE/selections/$SELECTION_ID/generate" -H "Content-Type: application/json" -d '{}')
echo "$GEN" | python3 -m json.tool
GEN_ID=$(echo "$GEN" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('id',''))" 2>/dev/null || echo "")

echo -e "\n=== 6. Ingest v2 (this changes '2.2 Precautions' -> '2.2 Usage Precautions') ==="
curl -s -X POST "$BASE/documents/ingest" \
  -F "document_name=CT-200 Manual" \
  -F "file=@data/ct200_manual_v2.pdf" | python3 -m json.tool

echo -e "\n=== 7. Confirm the OLD selection still resolves to the ORIGINAL v1 text ==="
curl -s "$BASE/nodes/$PRECAUTIONS_ID" | python3 -c "
import sys, json
n = json.load(sys.stdin)
print('heading:', n['heading'])
print('body:', n['body_text'][:80])
"

if [ -n "$GEN_ID" ]; then
  echo -e "\n=== 8. Check staleness of the earlier generation (should now be STALE) ==="
  curl -s "$BASE/generations/$GEN_ID/staleness" | python3 -m json.tool
else
  echo -e "\n(Skipping step 8 - no generation id from step 5, likely because GEMINI_API_KEY isn't set)"
fi

echo -e "\n=== Done ==="
