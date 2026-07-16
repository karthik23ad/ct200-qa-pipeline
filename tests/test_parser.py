"""
Unit tests targeting the structural irregularities called out in the
assignment: duplicate heading names under different parents, an
unnumbered heading, and table extraction. Run with: pytest tests/
"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.pdf_parser import parse_pdf

PDF_V1 = os.path.join(os.path.dirname(__file__), "..", "data", "ct200_manual.pdf")
PDF_V2 = os.path.join(os.path.dirname(__file__), "..", "data", "ct200_manual_v2.pdf")


def test_duplicate_heading_names_produce_distinct_nodes_with_correct_parents():
    """The manual has two sections both titled 'Troubleshooting' - one under
    '4. Maintenance', one under '5. Technical Support'. They must become two
    distinct nodes with different paths/parents, not be merged or confused."""
    nodes = parse_pdf(PDF_V1)
    troubleshooting_nodes = [n for n in nodes if n["heading"] == "4.2 Troubleshooting"
                              or n["heading"] == "5.2 Troubleshooting"]
    assert len(troubleshooting_nodes) == 2

    paths = {n["path"] for n in troubleshooting_nodes}
    assert "4. Maintenance > 4.2 Troubleshooting" in paths
    assert "5. Technical Support > 5.2 Troubleshooting" in paths

    # different body text - proves they weren't merged
    bodies = {n["body_text"] for n in troubleshooting_nodes}
    assert len(bodies) == 2

    # different parents (by index in the raw node list)
    parents = {n["parent_index"] for n in troubleshooting_nodes}
    assert len(parents) == 2


def test_unnumbered_heading_is_still_captured_as_a_top_level_node():
    """'Introduction' has no numbering prefix, unlike every other top-level
    heading ('1. Device Overview', etc). The parser must not assume every
    heading has a number - it should still be captured at level 1."""
    nodes = parse_pdf(PDF_V1)
    intro_nodes = [n for n in nodes if n["heading"] == "Introduction"]
    assert len(intro_nodes) == 1
    intro = intro_nodes[0]
    assert intro["level"] == 1
    assert intro["numbering_prefix"] is None
    assert "home-use automatic blood pressure monitor" in intro["body_text"]


def test_table_is_extracted_as_its_own_node_not_merged_into_body_text():
    """The device spec table (1.2 Specifications) must come through as a
    structured table node, not as jumbled loose body text under 1.2."""
    nodes = parse_pdf(PDF_V1)
    spec_heading = [n for n in nodes if n["heading"] == "1.2 Specifications"][0]
    assert spec_heading["body_text"] == ""  # no stray table text leaked into the heading node

    table_nodes = [n for n in nodes if n["is_table"] and "Specifications" in n["path"]]
    assert len(table_nodes) == 1
    table = table_nodes[0]
    assert "Pressure Range" in table["body_text"]
    assert "0-299 mmHg" in table["body_text"]


def test_multi_page_table_split_is_preserved_not_silently_merged():
    """The Error Codes table spans a page break (E1 on page 1, E2/E3 on page
    2). pdfplumber reports this as two separate table objects. Rather than
    guessing how to merge them (which could hide a column-mismatch), we keep
    them as two distinct table nodes - this test locks in that behavior."""
    nodes = parse_pdf(PDF_V1)
    error_tables = [n for n in nodes if n["is_table"] and "Error Codes" in n["path"]]
    assert len(error_tables) == 2
    combined_text = " ".join(t["body_text"] for t in error_tables)
    assert "E1" in combined_text
    assert "E2" in combined_text
    assert "E3" in combined_text


def test_content_hash_is_stable_for_identical_content_and_differs_when_changed():
    """Sanity check on the primitive staleness detection depends on: same
    heading+body -> same hash; different body -> different hash."""
    nodes_v1 = parse_pdf(PDF_V1)
    nodes_v1_again = parse_pdf(PDF_V1)

    intro_1 = [n for n in nodes_v1 if n["heading"] == "Introduction"][0]
    intro_2 = [n for n in nodes_v1_again if n["heading"] == "Introduction"][0]
    assert intro_1["content_hash"] == intro_2["content_hash"]

    nodes_v2 = parse_pdf(PDF_V2)
    precautions_v1 = [n for n in nodes_v1 if "Precautions" in n["heading"]][0]
    precautions_v2 = [n for n in nodes_v2 if "Precautions" in n["heading"]][0]
    assert precautions_v1["content_hash"] != precautions_v2["content_hash"]
