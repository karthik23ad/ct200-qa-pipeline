"""
Parses the CT-200 manual PDF into a flat list of "raw nodes" representing
a hierarchical tree. This does NOT touch the database - it just returns
plain dicts. The router/service layer is responsible for persisting them.

Strategy (see diagnostic.py for how these thresholds were found):
  - font size >= 15, bold  -> level 1 heading (top-level section)
  - font size 11-14, bold  -> level 2 heading (subsection)
  - everything else        -> body text, attached to the nearest heading
  - tables (detected via pdfplumber) become their own child node of the
    nearest heading, tagged is_table=True, with body_text holding a
    simple pipe-formatted rendering of the rows

Known limitation: this only detects 2 heading levels because that's what
exists in the CT-200 manual. A document with a level-3 heading would need
another font-size bucket added - documented as a known gap, not silently
mis-parsed (see APPROACH.md).
"""
import hashlib
import re
import fitz  # PyMuPDF
import pdfplumber

LEVEL1_MIN_SIZE = 15.0
LEVEL2_MIN_SIZE = 11.0
LEVEL2_MAX_SIZE = 14.9

NUMBERING_RE = re.compile(r"^(\d+(?:\.\d+)*)")


def _content_hash(heading: str, body_text: str) -> str:
    return hashlib.sha256(f"{heading}||{body_text}".encode("utf-8")).hexdigest()[:16]


def _extract_numbering(heading: str):
    m = NUMBERING_RE.match(heading.strip())
    return m.group(1) if m else None


def _classify_span(size: float, is_bold: bool):
    if is_bold and size >= LEVEL1_MIN_SIZE:
        return 1
    if is_bold and LEVEL2_MIN_SIZE <= size <= LEVEL2_MAX_SIZE:
        return 2
    return None  # body text


def _bbox_overlaps(y0, y1, table_bbox):
    t0, t1 = table_bbox[1], table_bbox[3]
    return not (y1 < t0 or y0 > t1)


def _extract_table_bboxes_and_rows(pdf_path):
    """Returns {page_num: [ (bbox, rows), ... ]} using pdfplumber's table finder,
    which gives us position info so we can splice tables into the right place
    in reading order (and avoid double-counting table cell text as body text)."""
    tables_by_page = {}
    with pdfplumber.open(pdf_path) as pdf:
        for page_num, page in enumerate(pdf.pages, start=1):
            found = page.find_tables()
            entries = []
            for t in found:
                rows = t.extract()
                if rows:
                    entries.append((t.bbox, rows))
            if entries:
                tables_by_page[page_num] = entries
    return tables_by_page


def _format_table(table_rows):
    lines = []
    for row in table_rows:
        clean = [c.strip() if c else "" for c in row]
        lines.append(" | ".join(clean))
    return "\n".join(lines)


def _extract_items(pdf_path):
    """
    Returns a single reading-order list of items, each one of:
      {"type": "heading", "level", "text", "page", "y"}
      {"type": "body", "text", "page", "y"}
      {"type": "table", "rows", "page", "y"}
    Text lines whose bounding box falls inside a detected table are
    excluded from heading/body extraction, since their content is
    represented once via the table item instead (avoids double-counting
    table cell text as loose body paragraphs).
    """
    doc = fitz.open(pdf_path)
    tables_by_page = _extract_table_bboxes_and_rows(pdf_path)

    items = []

    for page_num, page in enumerate(doc, start=1):
        page_tables = tables_by_page.get(page_num, [])
        blocks = page.get_text("dict")["blocks"]

        for block in blocks:
            if "lines" not in block:
                continue
            for line in block["lines"]:
                line_text_parts = []
                max_size = 0
                any_bold = False
                y0, y1 = line["bbox"][1], line["bbox"][3]
                for span in line["spans"]:
                    text = span["text"]
                    if not text.strip():
                        continue
                    line_text_parts.append(text)
                    max_size = max(max_size, span["size"])
                    if "Bold" in span["font"]:
                        any_bold = True
                line_text = "".join(line_text_parts).strip()
                if not line_text:
                    continue

                # Skip lines that fall inside a detected table's bounding box -
                # that text is represented once, via the table item.
                if any(_bbox_overlaps(y0, y1, bbox) for bbox, _ in page_tables):
                    continue

                # Skip title lines (the doc title may wrap across multiple lines,
                # all at the largest font size) - not a section heading.
                if round(max_size, 1) >= 18:
                    continue

                level = _classify_span(round(max_size, 1), any_bold)
                if level is not None:
                    items.append({"type": "heading", "level": level, "text": line_text,
                                  "page": page_num, "y": y0})
                else:
                    items.append({"type": "body", "text": line_text, "page": page_num, "y": y0})

        for bbox, rows in page_tables:
            items.append({"type": "table", "rows": rows, "page": page_num, "y": bbox[1]})

    items.sort(key=lambda it: (it["page"], it["y"]))
    return items


def parse_pdf(pdf_path):
    """
    Returns a flat list of raw node dicts, each with:
      heading, level, body_text, parent_index (index into this same list,
      or None for top-level), order_index, path, is_table, content_hash
    Body text lines get merged into the nearest open heading rather than
    becoming their own nodes - a "node" is a heading (or a table).
    """
    items = _extract_items(pdf_path)

    raw_nodes = []
    stack = []  # stack of indices into raw_nodes, representing open ancestor headings
    order_counter = 0

    def current_deepest_index():
        return stack[-1] if stack else None

    def ensure_preamble():
        """Body text or a table appearing before any heading gets a synthetic parent."""
        nonlocal order_counter
        node = {
            "heading": "Preamble", "level": 1, "body_text": "",
            "parent_index": None, "order_index": order_counter,
            "path": "Preamble", "is_table": False, "numbering_prefix": None,
        }
        order_counter += 1
        raw_nodes.append(node)
        stack.append(len(raw_nodes) - 1)
        return len(raw_nodes) - 1

    for item in items:
        if item["type"] == "heading":
            level = item["level"]
            while stack and raw_nodes[stack[-1]]["level"] >= level:
                stack.pop()
            parent_index = stack[-1] if stack else None
            parent_path = raw_nodes[parent_index]["path"] if parent_index is not None else ""
            path = f"{parent_path} > {item['text']}".strip(" >") if parent_path else item["text"]

            node = {
                "heading": item["text"],
                "level": level,
                "body_text": "",
                "parent_index": parent_index,
                "order_index": order_counter,
                "path": path,
                "is_table": False,
                "numbering_prefix": _extract_numbering(item["text"]),
            }
            order_counter += 1
            raw_nodes.append(node)
            stack.append(len(raw_nodes) - 1)

        elif item["type"] == "body":
            idx = current_deepest_index()
            if idx is None:
                idx = ensure_preamble()
            sep = " " if raw_nodes[idx]["body_text"] else ""
            raw_nodes[idx]["body_text"] += sep + item["text"]

        elif item["type"] == "table":
            idx = current_deepest_index()
            if idx is None:
                idx = ensure_preamble()
            parent_path = raw_nodes[idx]["path"]
            # Count existing table children of this parent - if a table was split
            # across a page break, pdfplumber reports it as separate table objects.
            # We keep them distinct rather than guessing how to merge them (see
            # APPROACH.md "known edge cases" - silently merging could hide a real
            # column-mismatch problem between the two halves).
            existing_tables = sum(
                1 for n in raw_nodes if n["parent_index"] == idx and n["is_table"]
            )
            suffix = f" ({existing_tables + 1})" if existing_tables > 0 else ""
            if existing_tables == 0:
                label = f"{raw_nodes[idx]['heading']} - Table"
            else:
                label = f"{raw_nodes[idx]['heading']} - Table{suffix}"
                # also rename the first table for consistency once we know there's >1
                for n in raw_nodes:
                    if n["parent_index"] == idx and n["is_table"] and n["heading"].endswith("- Table"):
                        n["heading"] = f"{raw_nodes[idx]['heading']} - Table (1)"
                        n["path"] = f"{parent_path} > Table (1)"
            table_node = {
                "heading": label,
                "level": raw_nodes[idx]["level"] + 1,
                "body_text": _format_table(item["rows"]),
                "parent_index": idx,
                "order_index": order_counter,
                "path": f"{parent_path} > Table{suffix}",
                "is_table": True,
                "numbering_prefix": None,
            }
            order_counter += 1
            raw_nodes.append(table_node)

    for n in raw_nodes:
        n["content_hash"] = _content_hash(n["heading"], n["body_text"])

    return raw_nodes
