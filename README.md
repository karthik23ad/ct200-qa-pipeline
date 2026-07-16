# CT-200 QA Pipeline

Turns the CardioTrack CT-200 manual (PDF) into a browsable, versioned tree,
and generates QA test-case ideas from sections you select — while tracking
whether those test cases are still valid as the document changes.

See `APPROACH.md` for the data model, design decisions, and the required
decision log.

## Setup

```bash
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` and set `GEMINI_API_KEY` (get a free key at
https://aistudio.google.com/apikey). Everything except the `/generate`
endpoint works without it.

## Run

```bash
uvicorn app.main:app --reload
```

API docs: http://localhost:8000/docs
The SQLite file `ct200.db` and the JSON store `tinydb_store.json` are
created automatically on first run (both are gitignored).

## Run tests

```bash
pytest tests/ -v
```

9 tests covering: duplicate-heading handling, unnumbered headings, table
extraction (including a table split across a page break), content
hashing, and version-matching (unchanged / renamed / new nodes, and that
old selections survive re-ingestion untouched).

## Triggering the v1 -> v2 re-ingestion flow

The two sample PDFs are in `data/`. `ct200_manual_v2.pdf` differs from
`ct200_manual.pdf` in three ways: one section is reworded (a pressure
threshold), one heading is renamed ("2.2 Precautions" -> "2.2 Usage
Precautions"), and one new subsection is added ("4.3 Battery
Replacement").

Run the full flow (server must be running):

```bash
./demo.sh
```

This ingests v1, browses it, creates a selection, generates test cases,
ingests v2, then proves (a) the old selection still resolves to the exact
original v1 text and (b) the earlier generation is now flagged stale.

Or manually:

```bash
# ingest v1
curl -X POST http://localhost:8000/documents/ingest \
  -F "document_name=CT-200 Manual" -F "file=@data/ct200_manual.pdf"

# ingest v2 as the next version of the same document
curl -X POST http://localhost:8000/documents/ingest \
  -F "document_name=CT-200 Manual" -F "file=@data/ct200_manual_v2.pdf"
```

## API overview

| Endpoint | Purpose |
|---|---|
| `POST /documents/ingest` | Ingest a PDF as a new version of a named document |
| `GET /documents/{id}/versions` | List all versions of a document |
| `GET /documents/{id}/sections?version=` | Top-level sections (default: latest) |
| `GET /nodes/{id}` | Node detail with children |
| `GET /search?q=` | Search headings/body text |
| `GET /nodes/{id}/diff` | Whether a node changed vs. the adjacent version |
| `POST /selections` | Create a version-pinned selection of node IDs |
| `GET /selections/{id}` | Retrieve a selection |
| `POST /selections/{id}/generate` | Generate 3-5 QA test cases from a selection via Gemini |
| `GET /generations?selection_id=` / `?node_id=` | Retrieve past generations |
| `GET /generations/{id}` | Retrieve one generation |
| `GET /generations/{id}/staleness` | Check whether a generation still reflects current document content |

## Using your own PDF instead of the samples

Replace the files in `data/`, or point `-F "file=@..."` at any PDF. Note:
this parser is tuned to the CT-200 manual's specific font-size hierarchy
(see `diagnostic.py`) — a differently-formatted PDF may need the size
thresholds in `app/services/pdf_parser.py` adjusted. This is intentional
per the assignment scope (not a generic PDF parser).
