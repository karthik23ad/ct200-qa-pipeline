"""
Matches nodes across two document versions so unchanged sections keep the
same `logical_id`, edited sections are flagged, and genuinely new sections
get a fresh logical_id.

Matching strategy (in priority order), justified in APPROACH.md:
  1. Same parent's logical_id + same numbering_prefix (e.g. both are "2.2"
     under the same parent) -> matched, even if the heading TEXT changed.
     This is what lets us survive "2.2 Precautions" -> "2.2 Usage Precautions".
  2. If no numbering prefix (e.g. "Introduction"), match by exact heading
     text + same parent logical_id (or both top-level with no parent).
  3. Anything left unmatched in the new version -> brand new logical_id
     ("new" node).
  4. Anything left unmatched in the old version -> reported as "removed"
     when diffing, but its row is simply not carried forward (we don't
     delete history, old version rows stay as-is).

Known failure mode (see APPROACH.md decision log): if a node's numbering
AND heading text both change in the same edit (e.g. "2.2 Precautions"
renumbered to "2.3 Usage Notes"), this strategy cannot tell that apart
from a delete+insert. We treat it as new+removed rather than guessing.
"""


def match_versions(old_nodes, new_nodes):
    """
    old_nodes / new_nodes: lists of dicts as produced by pdf_parser.parse_pdf,
    but old_nodes additionally carry 'logical_id' and 'id' (already persisted).
    Returns new_nodes, each annotated in-place with:
      - logical_id (reused from old match, or a fresh one to be assigned by caller)
      - match_status: "unchanged" | "changed" | "new"
      - matched_old (the matched old_node dict, or None)
    """
    # index old nodes by (parent_logical_id, numbering_prefix) and by (parent_logical_id, heading)
    by_prefix = {}
    by_heading = {}
    for on in old_nodes:
        parent_logical = on.get("parent_logical_id")
        if on.get("numbering_prefix"):
            by_prefix[(parent_logical, on["numbering_prefix"])] = on
        by_heading[(parent_logical, on["heading"])] = on

    used_old_ids = set()

    # first pass: assign logical_id to new_nodes' parents must already be resolved,
    # so caller must process new_nodes in tree order (parents before children).
    # This function assumes new_nodes already have 'parent_logical_id' populated
    # by the caller as it walks the tree top-down.
    for nn in new_nodes:
        parent_logical = nn.get("parent_logical_id")
        matched_old = None

        if nn.get("numbering_prefix"):
            key = (parent_logical, nn["numbering_prefix"])
            candidate = by_prefix.get(key)
            if candidate is not None and candidate["id"] not in used_old_ids:
                matched_old = candidate

        if matched_old is None:
            key = (parent_logical, nn["heading"])
            candidate = by_heading.get(key)
            if candidate is not None and candidate["id"] not in used_old_ids:
                matched_old = candidate

        if matched_old is not None:
            used_old_ids.add(matched_old["id"])
            nn["matched_old"] = matched_old
            nn["logical_id"] = matched_old["logical_id"]
            nn["match_status"] = (
                "unchanged" if matched_old["content_hash"] == nn["content_hash"] else "changed"
            )
        else:
            nn["matched_old"] = None
            nn["logical_id"] = None  # caller assigns a fresh uuid
            nn["match_status"] = "new"

    removed = [on for on in old_nodes if on["id"] not in used_old_ids]
    return new_nodes, removed
