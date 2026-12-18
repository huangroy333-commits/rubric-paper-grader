#!/usr/bin/env python3
"""
apply_word_revisions.py — Production-Grade Pure Python Stdlib OOXML Revision Tool (v2)

Features:
1. `--dump`: Exports numbered editable body paragraphs ([P01], [P02], ...) and flags
   protected complex blocks (tables, fields, hyperlinks, existing revisions/comments).
2. Surgical Word Track Changes (<w:del>, <w:ins>) + Sidebar Rubric Comments:
   - Preserves ALL original root xmlns:* declarations (fixes mc:Ignorable corruption).
   - Paragraph-indexed positioning with ambiguity, overlap, and empty-schema guards.
   - Multi-run <w:del> slicing preserving each run's exact <w:rPr> for lossless Reject All.
   - Dynamic OPC lookup for existing comments part (never hardcodes word/comments.xml).
   - Supports explicit actions: "replace", "delete", "comment_only".
   - Protects tables, field codes (w:fldChar / w:fldSimple), hyperlinks, and existing edits.
   - Atomic write via isolated temp directory; refuses path collisions or partial corruption.
3. Transparent Edit & Semantic Audit:
   - Word-level edit share (overall + Top 3 most-edited paragraphs).
   - Semantic sensitivity alerts (numbers, %, comparison symbols < > =, negations, citations).

Zero external dependencies (Python 3.9+ standard library only).
"""

from __future__ import annotations

import argparse
import copy
import difflib
import hashlib
import json
import posixpath
import re
import shutil
import sys
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
XML_NS = "http://www.w3.org/XML/1998/namespace"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"

W = f"{{{W_NS}}}"
R = f"{{{R_NS}}}"
MC = f"{{{MC_NS}}}"
XML_SPACE = f"{{{XML_NS}}}space"

COMMENTS_REL_TYPE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
)
COMMENTS_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"
)

STANDARD_NAMESPACES = {
    "w": W_NS,
    "r": R_NS,
    "mc": MC_NS,
    "wpc": "http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas",
    "cx": "http://schemas.microsoft.com/office/drawing/2014/chartex",
    "cx1": "http://schemas.microsoft.com/office/drawing/2015/9/8/chartex",
    "o": "urn:schemas-microsoft-com:office:office",
    "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
    "v": "urn:schemas-microsoft-com:vml",
    "wp14": "http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "w10": "urn:schemas-microsoft-com:office:word",
    "w14": "http://schemas.microsoft.com/office/word/2010/wordml",
    "w15": "http://schemas.microsoft.com/office/word/2012/wordml",
    "w16cid": "http://schemas.microsoft.com/office/word/2016/wordml/cid",
    "w16se": "http://schemas.microsoft.com/office/word/2016/wordml/symex",
    "w16cex": "http://schemas.microsoft.com/office/word/2018/wordml/cex",
    "w16": "http://schemas.microsoft.com/office/word/2018/wordml",
    "wpg": "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup",
    "wpi": "http://schemas.microsoft.com/office/word/2010/wordprocessingInk",
    "wne": "http://schemas.microsoft.com/office/word/2006/wordml",
    "wps": "http://schemas.microsoft.com/office/word/2010/wordprocessingShape",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
}

REVISION_ID_TAGS = {
    f"{W}del",
    f"{W}ins",
    f"{W}rPrChange",
    f"{W}pPrChange",
    f"{W}sectPrChange",
    f"{W}tblPrChange",
    f"{W}trPrChange",
    f"{W}tcPrChange",
    f"{W}tblGridChange",
    f"{W}moveFrom",
    f"{W}moveTo",
    f"{W}moveFromRangeStart",
    f"{W}moveFromRangeEnd",
    f"{W}moveToRangeStart",
    f"{W}moveToRangeEnd",
    f"{W}customXmlInsRangeStart",
    f"{W}customXmlDelRangeStart",
}

COMMENT_ID_TAGS = {
    f"{W}comment",
    f"{W}commentRangeStart",
    f"{W}commentRangeEnd",
    f"{W}commentReference",
}


# ---------------------------------------------------------------------------
# XML Namespace Preservation & Markup Compatibility Validation
# ---------------------------------------------------------------------------

def extract_root_xmlns(xml_bytes: bytes) -> Dict[str, str]:
    """Extract all xmlns:prefix="uri" declarations from the root opening tag."""
    text = xml_bytes.decode("utf-8", errors="ignore")
    # Find first non-declaration element tag
    m = re.search(r"<(?!\?|!)([A-Za-z0-9_.:-]+)([^>]*)>", text, re.DOTALL)
    if not m:
        return {}
    attrs = m.group(2)
    decls: Dict[str, str] = {}
    for prefix, uri in re.findall(r'xmlns:([A-Za-z0-9_.-]+)\s*=\s*"([^"]+)"', attrs):
        decls[prefix] = uri
    return decls


def register_xml_namespaces(xml_bytes: bytes) -> Dict[str, str]:
    """Register standard + original root xmlns declarations for ElementTree."""
    for prefix, uri in STANDARD_NAMESPACES.items():
        ET.register_namespace(prefix, uri)
    orig = extract_root_xmlns(xml_bytes)
    for prefix, uri in orig.items():
        try:
            ET.register_namespace(prefix, uri)
        except ValueError:
            pass
    return orig


def serialize_preserving_xmlns(root: ET.Element, orig_xmlns: Dict[str, str]) -> bytes:
    """
    Serialize ElementTree root to UTF-8 XML and restore any original root xmlns:*
    declarations that ElementTree omitted (critical for mc:Ignorable compatibility
    in Microsoft Word).
    """
    raw = ET.tostring(root, encoding="utf-8", xml_declaration=True).decode("utf-8")
    m = re.search(r"<(?!\?|!)([A-Za-z0-9_.:-]+)([^>]*?)(\s*/?)>", raw, re.DOTALL)
    if not m:
        raise ValueError("Failed to locate root element in serialized XML.")

    tag_name, attr_str, self_close = m.group(1), m.group(2), m.group(3)
    present_prefixes = set(re.findall(r'xmlns:([A-Za-z0-9_.-]+)\s*=', attr_str))

    missing_parts: List[str] = []
    for prefix, uri in orig_xmlns.items():
        if prefix not in present_prefixes:
            uri_esc = uri.replace("&", "&amp;").replace('"', "&quot;")
            missing_parts.append(f' xmlns:{prefix}="{uri_esc}"')

    if missing_parts:
        patched_tag = f"<{tag_name}{attr_str}{''.join(missing_parts)}{self_close}>"
        raw = raw[: m.start()] + patched_tag + raw[m.end() :]

    validate_mc_prefixes(raw)
    return raw.encode("utf-8")


def validate_mc_prefixes(xml_text: str) -> None:
    """
    Verify every prefix listed in mc:Ignorable or mc:Choice/@Requires has a bound
    xmlns:prefix declaration on the root element, and verify well-formed XML.
    """
    # Confirm parseable XML
    root = ET.fromstring(xml_text.encode("utf-8"))
    declared = set(extract_root_xmlns(xml_text.encode("utf-8")).keys())
    declared.add("xml")

    required_prefixes: Set[str] = set()
    ignorable = root.get(f"{MC}Ignorable", "")
    for p in ignorable.split():
        if p.strip():
            required_prefixes.add(p.strip())

    for choice in root.iter(f"{MC}Choice"):
        req = choice.get("Requires", "")
        for p in req.split():
            if p.strip():
                required_prefixes.add(p.strip())

    missing = sorted(p for p in required_prefixes if p not in declared)
    if missing:
        raise ValueError(
            f"Markup Compatibility validation failed: missing xmlns declarations for {missing}"
        )


# ---------------------------------------------------------------------------
# Plain Text -> Clean Academic .docx Builder
# ---------------------------------------------------------------------------

def create_minimal_docx_from_text(text_path: Path, out_docx: Path) -> None:
    """Create a clean, valid academic .docx from plain text or simple markdown."""
    raw = text_path.read_text(encoding="utf-8-sig")
    paragraphs = [p.strip() for p in re.split(r"\r?\n\s*\r?\n", raw) if p.strip()]
    if not paragraphs:
        paragraphs = [line.strip() for line in raw.splitlines() if line.strip()]

    p_xml_parts: List[str] = []
    for para in paragraphs:
        is_heading = para.startswith("#")
        clean = re.sub(r"^#+\s*", "", para).strip() if is_heading else para
        clean = clean.replace("\r\n", " ").replace("\n", " ")
        clean_esc = (
            clean.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        if is_heading:
            p_xml_parts.append(
                '<w:p><w:pPr><w:spacing w:before="240" w:after="120"/></w:pPr>'
                '<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/>'
                '<w:b/><w:sz w:val="26"/></w:rPr>'
                f'<w:t xml:space="preserve">{clean_esc}</w:t></w:r></w:p>'
            )
        else:
            p_xml_parts.append(
                '<w:p><w:pPr><w:spacing w:after="160" w:line="360" w:lineRule="auto"/></w:pPr>'
                '<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/>'
                '<w:sz w:val="24"/></w:rPr>'
                f'<w:t xml:space="preserve">{clean_esc}</w:t></w:r></w:p>'
            )

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W_NS}" xmlns:r="{R_NS}" xmlns:mc="{MC_NS}">'
        "<w:body>"
        + "".join(p_xml_parts)
        + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
        "</w:sectPr></w:body></w:document>"
    )

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Types xmlns="{CT_NS}">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )

    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{PKG_REL_NS}">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )

    doc_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{PKG_REL_NS}"></Relationships>'
    )

    with zipfile.ZipFile(out_docx, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels_xml.encode("utf-8"))
        zf.writestr("word/document.xml", document_xml.encode("utf-8"))
        zf.writestr("word/_rels/document.xml.rels", doc_rels_xml.encode("utf-8"))


# ---------------------------------------------------------------------------
# Safe Paragraph & Run Inspection (Protecting Fields, Tables, Links, Existing Edits)
# ---------------------------------------------------------------------------

def get_top_level_body_elements(doc_root: ET.Element) -> Tuple[List[ET.Element], List[str]]:
    """
    Return direct <w:p> children of <w:body> (1-based indexed) and summaries of
    non-paragraph top-level blocks (like tables) so tables are never corrupted.
    """
    body = doc_root.find(f"{W}body")
    if body is None:
        raise ValueError("Invalid Word document: missing <w:body>.")
    paragraphs: List[ET.Element] = []
    skipped_blocks: List[str] = []
    tbl_idx = 0
    for child in list(body):
        if child.tag == f"{W}p":
            paragraphs.append(child)
        elif child.tag == f"{W}tbl":
            tbl_idx += 1
            skipped_blocks.append(f"Table #{tbl_idx} (read-only; comment via Markdown)")
    return paragraphs, skipped_blocks


def get_plain_run_text(run_elem: ET.Element) -> Optional[str]:
    """
    Extract text ONLY from a plain <w:r> containing solely <w:rPr>, harmless
    pagination cache <w:lastRenderedPageBreak>, and <w:t>.
    Returns None for runs containing fldChar, instrText, drawings, tabs, breaks,
    footnoteReference, commentReference, etc.
    """
    if run_elem.tag != f"{W}r":
        return None
    parts: List[str] = []
    has_text = False
    for child in run_elem:
        if child.tag in (f"{W}rPr", f"{W}lastRenderedPageBreak"):
            continue
        if child.tag == f"{W}t":
            has_text = True
            parts.append(child.text or "")
        else:
            return None
    return "".join(parts) if has_text else None


def get_safe_editable_segments(
    p_elem: ET.Element,
) -> Tuple[List[List[Tuple[ET.Element, str]]], List[str]]:
    """
    Walk direct children of <w:p> and return contiguous editable plain-text <w:r>
    segments while skipping:
    - Complex fields (between w:fldChar begin and end) and w:fldSimple
    - Existing comment anchor ranges (between w:commentRangeStart and w:commentRangeEnd)
    - Hyperlinks, existing w:del / w:ins / w:moveFrom / w:moveTo, drawings, footnotes
    Note: <w:proofErr> is treated as transparent within an editable segment without
    mutating the DOM during inspection.
    """
    segments: List[List[Tuple[ET.Element, str]]] = []
    current: List[Tuple[ET.Element, str]] = []
    flags: Set[str] = set()

    field_depth = 0
    active_comments: Set[str] = set()

    def flush():
        nonlocal current
        if current:
            segments.append(current)
            current = []

    for child in list(p_elem):
        tag = child.tag

        if tag == f"{W}pPr":
            continue

        if tag == f"{W}proofErr":
            # Transparent spellcheck marker — does not break segment
            continue

        if tag == f"{W}commentRangeStart":
            cid = child.get(f"{W}id", "")
            active_comments.add(cid)
            flags.add("existing_comment")
            flush()
            continue

        if tag == f"{W}commentRangeEnd":
            cid = child.get(f"{W}id", "")
            active_comments.discard(cid)
            flush()
            continue

        if tag in (f"{W}fldSimple", f"{W}hyperlink", f"{W}del", f"{W}ins", f"{W}moveFrom", f"{W}moveTo"):
            flags.add(tag.replace(W, ""))
            flush()
            continue

        if tag == f"{W}r":
            # Check for complex field state transitions inside this run
            fld_chars = list(child.findall(f"{W}fldChar"))
            if fld_chars:
                flags.add("complex_field")
                flush()
                for fc in fld_chars:
                    ftype = fc.get(f"{W}fldCharType", "")
                    if ftype == "begin":
                        field_depth += 1
                    elif ftype == "end":
                        field_depth = max(0, field_depth - 1)
                continue

            if field_depth > 0:
                flags.add("complex_field")
                flush()
                continue

            if active_comments:
                flush()
                continue

            txt = get_plain_run_text(child)
            if txt is not None:
                current.append((child, txt))
            else:
                if child.find(f"{W}footnoteReference") is not None:
                    flags.add("footnote_ref")
                flush()
            continue

        # Any other unknown child node safely breaks segment
        flush()

    flush()
    return segments, sorted(flags)


def extract_paragraph_display_text(p_elem: ET.Element) -> str:
    """Plain readable text of a paragraph (excluding <w:delText>)."""
    parts: List[str] = []
    for t_elem in p_elem.iter(f"{W}t"):
        parts.append(t_elem.text or "")
    return "".join(parts)


# ---------------------------------------------------------------------------
# Matching (Exact First, Normalized Fallback, Disambiguation + Overlap Guard)
# ---------------------------------------------------------------------------

def normalize_with_index_map(text: str) -> Tuple[str, List[int]]:
    quote_map = {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u00a0": " ",
    }
    norm_chars: List[str] = []
    idx_map: List[int] = []
    prev_space = False
    for i, ch in enumerate(text):
        ch_n = quote_map.get(ch, ch)
        if ch_n.isspace():
            if not prev_space:
                norm_chars.append(" ")
                idx_map.append(i)
                prev_space = True
        else:
            norm_chars.append(ch_n)
            idx_map.append(i)
            prev_space = False
    return "".join(norm_chars), idx_map


def find_all_matches_in_text(haystack: str, needle: str) -> List[Tuple[int, int, str]]:
    """
    Return all matches as (start, end, mode) where mode is 'exact' or 'normalized'.
    If any exact matches exist, return ONLY exact matches so fuzzy matching never
    overrides an exact match.
    """
    if not needle:
        return []

    exact_hits: List[Tuple[int, int, str]] = []
    start = 0
    while True:
        pos = haystack.find(needle, start)
        if pos == -1:
            break
        exact_hits.append((pos, pos + len(needle), "exact"))
        start = pos + 1
    if exact_hits:
        return exact_hits

    norm_hay, hay_map = normalize_with_index_map(haystack)
    norm_needle, _ = normalize_with_index_map(needle.strip())
    if not norm_needle:
        return []

    norm_hits: List[Tuple[int, int, str]] = []
    start = 0
    while True:
        npos = norm_hay.find(norm_needle, start)
        if npos == -1:
            break
        orig_s = hay_map[npos]
        orig_e = hay_map[npos + len(norm_needle) - 1] + 1
        norm_hits.append((orig_s, orig_e, "normalized"))
        start = npos + 1
    return norm_hits


def filter_by_context(
    seg_text: str,
    hits: List[Tuple[int, int, str]],
    context_before: str,
    context_after: str,
) -> List[Tuple[int, int, str]]:
    if len(hits) <= 1 or (not context_before and not context_after):
        return hits

    nb, _ = normalize_with_index_map(context_before.strip())
    na, _ = normalize_with_index_map(context_after.strip())

    filtered: List[Tuple[int, int, str]] = []
    for s, e, mode in hits:
        left_raw = seg_text[max(0, s - max(len(context_before) + 20, 40)) : s]
        right_raw = seg_text[e : min(len(seg_text), e + max(len(context_after) + 20, 40))]
        left_n, _ = normalize_with_index_map(left_raw)
        right_n, _ = normalize_with_index_map(right_raw)
        ok_b = (not nb) or left_n.endswith(nb) or (nb in left_n)
        ok_a = (not na) or right_n.startswith(na) or (na in right_n)
        if ok_b and ok_a:
            filtered.append((s, e, mode))
    return filtered


# ---------------------------------------------------------------------------
# Lossless Multi-Run Slicing & OOXML Node Builders
# ---------------------------------------------------------------------------

def rpr_signature(rpr: Optional[ET.Element]) -> bytes:
    if rpr is None:
        return b""
    return ET.tostring(rpr, encoding="utf-8")


def make_run_with_text(
    text: str, template_rpr: Optional[ET.Element], is_del: bool = False
) -> ET.Element:
    run = ET.Element(f"{W}r")
    if template_rpr is not None:
        run.append(copy.deepcopy(template_rpr))
    t_elem = ET.SubElement(run, f"{W}delText" if is_del else f"{W}t")
    t_elem.set(XML_SPACE, "preserve")
    t_elem.text = text
    return run


def build_surgical_nodes(
    action: str,
    sliced_orig_runs: List[Tuple[str, Optional[ET.Element]]],
    revised_text: str,
    comment_id: int,
    rev_id_del: int,
    rev_id_ins: int,
    author: str,
    iso_date: str,
) -> Tuple[List[ET.Element], bool]:
    """
    Build OOXML nodes for 'replace', 'delete', or 'comment_only'.
    For <w:del>, preserves EACH original run slice's exact <w:rPr> so Microsoft Word's
    'Reject Change' restores original text AND formatting losslessly.
    Returns (nodes, has_mixed_source_styles).
    """
    unique_styles = {rpr_signature(rpr) for _, rpr in sliced_orig_runs}
    has_mixed_styles = len(unique_styles) > 1
    first_rpr = sliced_orig_runs[0][1] if sliced_orig_runs else None

    nodes: List[ET.Element] = []

    c_start = ET.Element(f"{W}commentRangeStart")
    c_start.set(f"{W}id", str(comment_id))
    nodes.append(c_start)

    if action == "comment_only":
        for chunk_txt, chunk_rpr in sliced_orig_runs:
            nodes.append(make_run_with_text(chunk_txt, chunk_rpr, is_del=False))
    else:
        # <w:del> with per-run lossless formatting preservation
        del_elem = ET.Element(f"{W}del")
        del_elem.set(f"{W}id", str(rev_id_del))
        del_elem.set(f"{W}author", author)
        del_elem.set(f"{W}date", iso_date)
        for chunk_txt, chunk_rpr in sliced_orig_runs:
            del_elem.append(make_run_with_text(chunk_txt, chunk_rpr, is_del=True))
        nodes.append(del_elem)

        if action == "replace" and revised_text:
            ins_elem = ET.Element(f"{W}ins")
            ins_elem.set(f"{W}id", str(rev_id_ins))
            ins_elem.set(f"{W}author", author)
            ins_elem.set(f"{W}date", iso_date)
            ins_elem.append(make_run_with_text(revised_text, first_rpr, is_del=False))
            nodes.append(ins_elem)

    c_end = ET.Element(f"{W}commentRangeEnd")
    c_end.set(f"{W}id", str(comment_id))
    nodes.append(c_end)

    c_ref_run = ET.Element(f"{W}r")
    c_ref_rpr = ET.SubElement(c_ref_run, f"{W}rPr")
    c_ref_style = ET.SubElement(c_ref_rpr, f"{W}rStyle")
    c_ref_style.set(f"{W}val", "CommentReference")
    c_ref = ET.SubElement(c_ref_run, f"{W}commentReference")
    c_ref.set(f"{W}id", str(comment_id))
    nodes.append(c_ref_run)

    return nodes, has_mixed_styles


def apply_segment_edits_batch(
    p_elem: ET.Element,
    seg: List[Tuple[ET.Element, str]],
    plan_items: List[Dict],
    next_cid: int,
    next_rid: int,
    author: str,
    iso_date: str,
) -> Tuple[List[Tuple[Dict, str, bool, int]], int, int]:
    """
    Single-pass atomic segment rebuilder: handles multiple non-overlapping edits
    even when several edits share the exact same <w:r> element.
    Preserves every untouched run and each original run's exact <w:rPr> inside <w:del>.
    Only touches DOM children between the first and last affected runs.
    """
    # Map each run in seg to its character interval [r_s, r_e)
    run_spans: List[Tuple[ET.Element, str, Optional[ET.Element], int, int]] = []
    cursor = 0
    for r_elem, r_txt in seg:
        r_s = cursor
        r_e = cursor + len(r_txt)
        run_spans.append((r_elem, r_txt, r_elem.find(f"{W}rPr"), r_s, r_e))
        cursor = r_e

    sorted_plans = sorted(plan_items, key=lambda x: x["start"])
    min_edit_start = sorted_plans[0]["start"]
    max_edit_end = sorted_plans[-1]["end"]

    # Limit DOM mutation strictly to the runs overlapped by [min_edit_start, max_edit_end)
    affected_runs = [
        rs for rs in run_spans if rs[4] > min_edit_start and rs[3] < max_edit_end
    ]
    window_start = affected_runs[0][3]
    window_end = affected_runs[-1][4]

    def slice_runs_between(lo: int, hi: int) -> List[Tuple[str, Optional[ET.Element]]]:
        chunks: List[Tuple[str, Optional[ET.Element]]] = []
        for _, r_txt, r_rpr, r_s, r_e in affected_runs:
            if r_e <= lo or r_s >= hi:
                continue
            sub_s = max(0, lo - r_s)
            sub_e = min(len(r_txt), hi - r_s)
            piece = r_txt[sub_s:sub_e]
            if piece:
                chunks.append((piece, r_rpr))
        return chunks

    replacement_nodes: List[ET.Element] = []
    applied_meta: List[Tuple[Dict, str, bool, int]] = []
    pos = window_start

    for pi in sorted_plans:
        es, ee = pi["start"], pi["end"]
        if pos < es:
            for txt_chunk, rpr_chunk in slice_runs_between(pos, es):
                replacement_nodes.append(make_run_with_text(txt_chunk, rpr_chunk, is_del=False))

        orig_slices = slice_runs_between(es, ee)
        matched_actual = "".join(c for c, _ in orig_slices)
        rec = pi["rec"]
        cid = next_cid
        rev_nodes, has_mixed = build_surgical_nodes(
            action=rec["action"],
            sliced_orig_runs=orig_slices,
            revised_text=rec["revised"],
            comment_id=cid,
            rev_id_del=next_rid,
            rev_id_ins=next_rid + 1,
            author=author,
            iso_date=iso_date,
        )
        replacement_nodes.extend(rev_nodes)
        applied_meta.append((rec, matched_actual, has_mixed, cid))
        next_cid += 1
        next_rid += 2
        pos = ee

    if pos < window_end:
        for txt_chunk, rpr_chunk in slice_runs_between(pos, window_end):
            replacement_nodes.append(make_run_with_text(txt_chunk, rpr_chunk, is_del=False))

    children = list(p_elem)
    first_child_idx = children.index(affected_runs[0][0])
    last_child_idx = children.index(affected_runs[-1][0])

    to_remove = children[first_child_idx : last_child_idx + 1]
    for node in to_remove:
        if node.tag not in (f"{W}r", f"{W}proofErr"):
            raise RuntimeError(
                f"Unexpected protected element {node.tag} inside editable span."
            )
    for node in to_remove:
        p_elem.remove(node)

    for offset, node in enumerate(replacement_nodes):
        p_elem.insert(first_child_idx + offset, node)

    return applied_meta, next_cid, next_rid


# ---------------------------------------------------------------------------
# OPC Dynamic Comments Part Resolution & ID Allocation
# ---------------------------------------------------------------------------

def resolve_comments_part_name(rels_bytes: Optional[bytes]) -> Tuple[str, bool]:
    """
    Inspect word/_rels/document.xml.rels to find the actual comments part path
    via OPC relationship type. Returns (zip_member_path, already_linked).
    """
    if not rels_bytes:
        return "word/comments.xml", False

    root = ET.fromstring(rels_bytes)
    for rel in root.findall(f"{{{PKG_REL_NS}}}Relationship"):
        if rel.get("Type") == COMMENTS_REL_TYPE:
            target = rel.get("Target", "comments.xml").strip()
            if target.startswith("/"):
                resolved = target.lstrip("/")
            else:
                resolved = posixpath.normpath(posixpath.join("word", target))
            return resolved, True
    return "word/comments.xml", False


def ensure_comments_content_type(ct_bytes: bytes, part_path: str) -> bytes:
    ET.register_namespace("", CT_NS)
    root = ET.fromstring(ct_bytes)
    part_name = "/" + part_path.lstrip("/")
    for ov in root.findall(f"{{{CT_NS}}}Override"):
        if ov.get("PartName", "").lower() == part_name.lower():
            return ET.tostring(root, encoding="utf-8", xml_declaration=True)
    ov = ET.SubElement(root, f"{{{CT_NS}}}Override")
    ov.set("PartName", part_name)
    ov.set("ContentType", COMMENTS_CONTENT_TYPE)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def ensure_comments_relationship(rels_bytes: Optional[bytes], part_path: str) -> bytes:
    ET.register_namespace("", PKG_REL_NS)
    root = (
        ET.fromstring(rels_bytes)
        if rels_bytes
        else ET.Element(f"{{{PKG_REL_NS}}}Relationships")
    )
    used_ids: Set[str] = set()
    for rel in root.findall(f"{{{PKG_REL_NS}}}Relationship"):
        used_ids.add(rel.get("Id", ""))
        if rel.get("Type") == COMMENTS_REL_TYPE:
            return ET.tostring(root, encoding="utf-8", xml_declaration=True)

    idx = 1
    while f"rId{idx}" in used_ids:
        idx += 1
    rel_target = posixpath.relpath(part_path, "word")
    new_rel = ET.SubElement(root, f"{{{PKG_REL_NS}}}Relationship")
    new_rel.set("Id", f"rId{idx}")
    new_rel.set("Type", COMMENTS_REL_TYPE)
    new_rel.set("Target", rel_target)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def find_max_existing_ids(
    doc_root: ET.Element, comments_root: Optional[ET.Element]
) -> Tuple[int, int]:
    """Scan all existing comment and revision/move/property-change IDs to avoid collisions."""
    max_cid = -1
    max_rid = 0
    for elem in doc_root.iter():
        val = elem.get(f"{W}id")
        if not val or not val.isdigit():
            continue
        iv = int(val)
        if elem.tag in COMMENT_ID_TAGS:
            max_cid = max(max_cid, iv)
        elif elem.tag in REVISION_ID_TAGS:
            max_rid = max(max_rid, iv)
        else:
            # Defensive ceiling against other w:id elements
            max_rid = max(max_rid, iv)

    if comments_root is not None:
        for c in comments_root.findall(f"{W}comment"):
            val = c.get(f"{W}id")
            if val and val.isdigit():
                max_cid = max(max_cid, int(val))

    return max_cid, max_rid


def append_comment_element(
    comments_root: ET.Element,
    comment_id: int,
    author: str,
    initials: str,
    iso_date: str,
    criterion: str,
    action: str,
    severity: str,
    body_text: str,
) -> None:
    c_elem = ET.SubElement(comments_root, f"{W}comment")
    c_elem.set(f"{W}id", str(comment_id))
    c_elem.set(f"{W}author", author)
    c_elem.set(f"{W}initials", initials)
    c_elem.set(f"{W}date", iso_date)

    p_head = ET.SubElement(c_elem, f"{W}p")
    r_head = ET.SubElement(p_head, f"{W}r")
    rpr_head = ET.SubElement(r_head, f"{W}rPr")
    ET.SubElement(rpr_head, f"{W}b")
    color = ET.SubElement(rpr_head, f"{W}color")
    color.set(f"{W}val", "B91C1C" if severity.lower() == "high" else "1D4ED8")
    t_head = ET.SubElement(r_head, f"{W}t")
    t_head.set(XML_SPACE, "preserve")
    mode_tag = " [仅批注·待补材料]" if action == "comment_only" else ""
    t_head.text = f"【{criterion or 'Rubric 批注'}】{mode_tag}"

    for line in body_text.splitlines():
        line = line.strip()
        if not line:
            continue
        p_body = ET.SubElement(c_elem, f"{W}p")
        r_body = ET.SubElement(p_body, f"{W}r")
        t_body = ET.SubElement(r_body, f"{W}t")
        t_body.set(XML_SPACE, "preserve")
        t_body.text = line


# ---------------------------------------------------------------------------
# Word-Level Edit Volume & Semantic Sensitivity Audit
# ---------------------------------------------------------------------------

def count_words(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*", text))


def compute_edit_word_delta(original: str, revised: str) -> int:
    orig_tokens = re.findall(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*", original.lower())
    rev_tokens = re.findall(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*", revised.lower())
    sm = difflib.SequenceMatcher(None, orig_tokens, rev_tokens)
    changed = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            changed += max(i2 - i1, j2 - j1)
    return changed


def detect_semantic_alerts(original: str, revised: str, action: str) -> List[str]:
    """
    Detect sensitive semantic/statistical changes that plain word counts miss:
    numbers, percentages, comparison operators (< > <= >= =), negations,
    citations/years, and strong scope qualifiers.
    """
    if action == "comment_only":
        return []

    alerts: List[str] = []

    num_re = re.compile(r"\d+(?:\.\d+)?%?")
    if num_re.findall(original) != num_re.findall(revised):
        alerts.append("数字/百分比发生变化（请核对原数据）")

    op_re = re.compile(r"<=|>=|!=|[<>≤≥=±]")
    if op_re.findall(original) != op_re.findall(revised):
        alerts.append("比较符号/统计符号发生变化（如 < > =）")

    neg_re = re.compile(
        r"\b(not|no|never|neither|nor|none|without|cannot|can't|don't|doesn't|didn't|fail|fails|failed|unlikely)\b",
        re.IGNORECASE,
    )
    if [w.lower() for w in neg_re.findall(original)] != [
        w.lower() for w in neg_re.findall(revised)
    ]:
        alerts.append("否定词发生变化（请核对论点极性）")

    cite_re = re.compile(r"\([^)]*(?:19|20)\d{2}[^)]*\)|\b(?:19|20)\d{2}\b")
    if cite_re.findall(original) != cite_re.findall(revised):
        alerts.append("文献引用或年份发生变化（严禁编造或删漏引文）")

    qual_re = re.compile(
        r"\b(only|always|never|must|all|every|exclusively|solely|proves|proved|definitely)\b",
        re.IGNORECASE,
    )
    if [w.lower() for w in qual_re.findall(original)] != [
        w.lower() for w in qual_re.findall(revised)
    ]:
        alerts.append("限定条件/绝对化词发生变化（请核对主张强度）")

    return alerts


# ---------------------------------------------------------------------------
# Safe Brief-Aligned Formatting Inspection & Application (Pure OOXML Stdlib)
# ---------------------------------------------------------------------------

REF_HEADING_RE = re.compile(
    r"^(?:references|bibliography|works\s+cited|reference\s+list)\s*:?$", re.IGNORECASE
)
APPENDIX_HEADING_RE = re.compile(r"^appendi(?:x|ces)\b", re.IGNORECASE)


def _ensure_ppr(p_elem: ET.Element) -> ET.Element:
    ppr = p_elem.find(f"{W}pPr")
    if ppr is None:
        ppr = ET.Element(f"{W}pPr")
        p_elem.insert(0, ppr)
    return ppr


def _ensure_rpr(r_elem: ET.Element) -> ET.Element:
    rpr = r_elem.find(f"{W}rPr")
    if rpr is None:
        rpr = ET.Element(f"{W}rPr")
        r_elem.insert(0, rpr)
    return rpr


def _insert_ppr_child(ppr: ET.Element, tag_local: str) -> ET.Element:
    """Find or insert a w:pPr child in schema-safe order."""
    full_tag = f"{W}{tag_local}"
    existing = ppr.find(full_tag)
    if existing is not None:
        return existing
    order = [
        "pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr",
        "widowControl", "numPr", "suppressLineNumbers", "pBdr", "shd",
        "tabs", "suppressAutoHyphens", "kinsoku", "wordWrap", "overflowPunct",
        "topLinePunct", "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd",
        "snapToGrid", "spacing", "ind", "contextualSpacing", "mirrorIndents",
        "suppressOverlap", "jc", "textDirection", "textAlignment", "textboxTightWrap",
        "outlineLvl", "divId", "cnfStyle", "rPr", "sectPr", "pPrChange",
    ]
    target_rank = order.index(tag_local) if tag_local in order else len(order)
    elem = ET.Element(full_tag)
    for idx, child in enumerate(list(ppr)):
        local = child.tag.split("}")[-1] if "}" in child.tag else child.tag
        c_rank = order.index(local) if local in order else len(order)
        if c_rank > target_rank:
            ppr.insert(idx, elem)
            return elem
    ppr.append(elem)
    return elem


def _insert_rpr_child(rpr: ET.Element, tag_local: str) -> ET.Element:
    """Find or insert a w:rPr child in schema-safe order."""
    full_tag = f"{W}{tag_local}"
    existing = rpr.find(full_tag)
    if existing is not None:
        return existing
    order = [
        "rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps",
        "strike", "dstrike", "outline", "shadow", "emboss", "imprint",
        "noProof", "snapToGrid", "vanish", "webHidden", "color", "spacing",
        "w", "kern", "position", "sz", "szCs", "highlight", "u", "effect",
        "bdr", "shd", "fitText", "vertAlign", "rtl", "cs", "em", "lang",
        "eastAsianLayout", "specVanish", "oMath", "rPrChange",
    ]
    target_rank = order.index(tag_local) if tag_local in order else len(order)
    elem = ET.Element(full_tag)
    for idx, child in enumerate(list(rpr)):
        local = child.tag.split("}")[-1] if "}" in child.tag else child.tag
        c_rank = order.index(local) if local in order else len(order)
        if c_rank > target_rank:
            rpr.insert(idx, elem)
            return elem
    rpr.append(elem)
    return elem


def _paragraph_has_protected_layout(p_elem: ET.Element) -> bool:
    for elem in p_elem.iter():
        if elem.tag in (f"{W}fldChar", f"{W}fldSimple", f"{W}drawing", f"{W}pict"):
            return True
    return False


def _parse_style_defaults(styles_bytes: Optional[bytes]) -> Dict:
    """Read docDefaults and Normal style fallback font/size/spacing from word/styles.xml."""
    res: Dict = {"font_name": None, "font_size_pt": None, "line_spacing": None}
    if not styles_bytes:
        return res
    try:
        sroot = ET.fromstring(styles_bytes)
    except ET.ParseError:
        return res

    def _read_rpr(rpr: Optional[ET.Element]) -> None:
        if rpr is None:
            return
        rf = rpr.find(f"{W}rFonts")
        if rf is not None:
            fn = rf.get(f"{W}ascii") or rf.get(f"{W}hAnsi") or rf.get(f"{W}asciiTheme")
            if fn:
                res["font_name"] = fn
        sz = rpr.find(f"{W}sz")
        if sz is not None and (sz.get(f"{W}val") or "").isdigit():
            res["font_size_pt"] = round(int(sz.get(f"{W}val")) / 2.0, 1)

    def _read_ppr(ppr: Optional[ET.Element]) -> None:
        if ppr is None:
            return
        sp = ppr.find(f"{W}spacing")
        if sp is not None and (sp.get(f"{W}line") or "").isdigit():
            lv = int(sp.get(f"{W}line"))
            rule = sp.get(f"{W}lineRule", "auto")
            res["line_spacing"] = (
                f"{round(lv / 240.0, 2)}x" if rule == "auto" else f"{round(lv / 20.0, 1)}pt({rule})"
            )

    dd = sroot.find(f"{W}docDefaults")
    if dd is not None:
        rdef = dd.find(f"{W}rPrDefault")
        if rdef is not None:
            _read_rpr(rdef.find(f"{W}rPr"))
        pdef = dd.find(f"{W}pPrDefault")
        if pdef is not None:
            _read_ppr(pdef.find(f"{W}pPr"))

    for st in sroot.findall(f"{W}style"):
        if st.get(f"{W}type") == "paragraph" and (
            st.get(f"{W}styleId") == "Normal" or st.get(f"{W}default") == "1"
        ):
            _read_rpr(st.find(f"{W}rPr"))
            _read_ppr(st.find(f"{W}pPr"))
            break
    return res


def inspect_current_formatting(
    doc_root: ET.Element,
    paragraphs: List[ET.Element],
    styles_bytes: Optional[bytes] = None,
) -> Dict:
    """Summarize existing document margins, body fonts, line spacing, and References indent."""
    defaults = _parse_style_defaults(styles_bytes)
    margins_in: Optional[Dict[str, float]] = None
    sect_prs = list(doc_root.iter(f"{W}sectPr"))
    if sect_prs:
        pg_mar = sect_prs[-1].find(f"{W}pgMar")
        if pg_mar is not None:
            m: Dict[str, float] = {}
            for side in ("top", "bottom", "left", "right"):
                val = pg_mar.get(f"{W}{side}")
                if val and val.isdigit():
                    m[side] = round(int(val) / 1440.0, 2)
            if m:
                margins_in = m

    font_counts: Dict[str, int] = {}
    size_counts: Dict[float, int] = {}
    spacing_counts: Dict[str, int] = {}
    ref_heading_idx: Optional[int] = None
    ref_total = 0
    ref_hanging = 0

    for idx, p_elem in enumerate(paragraphs, 1):
        txt = extract_paragraph_display_text(p_elem).strip()
        if not txt:
            continue
        if ref_heading_idx is None and REF_HEADING_RE.match(txt):
            ref_heading_idx = idx
            continue
        if ref_heading_idx is not None and not APPENDIX_HEADING_RE.match(txt):
            ref_total += 1
            ppr = p_elem.find(f"{W}pPr")
            ind = ppr.find(f"{W}ind") if ppr is not None else None
            if ind is not None and ind.get(f"{W}hanging"):
                ref_hanging += 1
            continue  # Exclude References from body font/spacing stats

        ppr = p_elem.find(f"{W}pPr")
        sp = ppr.find(f"{W}spacing") if ppr is not None else None
        sp_label: Optional[str] = None
        if sp is not None and (sp.get(f"{W}line") or "").isdigit():
            lv = int(sp.get(f"{W}line"))
            rule = sp.get(f"{W}lineRule", "auto")
            sp_label = f"{round(lv / 240.0, 2)}x" if rule == "auto" else f"{round(lv / 20.0, 1)}pt({rule})"
        elif defaults["line_spacing"]:
            sp_label = defaults["line_spacing"]
        if sp_label:
            spacing_counts[sp_label] = spacing_counts.get(sp_label, 0) + 1

        for r_elem in p_elem.findall(f"{W}r"):
            r_txt = "".join(t.text or "" for t in r_elem.findall(f"{W}t")).strip()
            if not r_txt:
                continue
            rpr = r_elem.find(f"{W}rPr")
            rf = rpr.find(f"{W}rFonts") if rpr is not None else None
            fn = (rf.get(f"{W}ascii") or rf.get(f"{W}hAnsi") or rf.get(f"{W}asciiTheme")) if rf is not None else defaults["font_name"]
            if fn:
                font_counts[fn] = font_counts.get(fn, 0) + 1
            sz = rpr.find(f"{W}sz") if rpr is not None else None
            if sz is not None and (sz.get(f"{W}val") or "").isdigit():
                pt = round(int(sz.get(f"{W}val")) / 2.0, 1)
                size_counts[pt] = size_counts.get(pt, 0) + 1
            elif defaults["font_size_pt"] is not None:
                pt = float(defaults["font_size_pt"])
                size_counts[pt] = size_counts.get(pt, 0) + 1

    dom_font = max(font_counts.items(), key=lambda x: x[1])[0] if font_counts else "inherited(style)"
    dom_size = max(size_counts.items(), key=lambda x: x[1])[0] if size_counts else "inherited(style)"
    dom_spacing = max(spacing_counts.items(), key=lambda x: x[1])[0] if spacing_counts else "inherited(style)"
    return {
        "margins_in": margins_in,
        "dominant_body_font_name": dom_font,
        "dominant_body_font_size_pt": dom_size,
        "dominant_body_line_spacing": dom_spacing,
        "body_size_distribution": {str(k): v for k, v in sorted(size_counts.items())},
        "body_spacing_distribution": spacing_counts,
        "references_heading_index": ref_heading_idx,
        "references_entries_with_hanging_indent": f"{ref_hanging}/{ref_total}" if ref_heading_idx else None,
    }


def apply_safe_formatting(
    doc_root: ET.Element, paragraphs: List[ET.Element], fmt_spec: Dict
) -> Dict:
    """
    Safely apply explicit Brief-mandated layout rules (font, size, line spacing,
    page margins, References hanging indent) to top-level body paragraphs only.
    Never mutates tables, headers/footers, fields/TOC, drawings, or <w:del> runs.
    Touches ZERO words (0% impact on word count or AI phrasing).
    """
    font_name = fmt_spec.get("font_name")
    font_size_pt = fmt_spec.get("font_size_pt")
    line_spacing = fmt_spec.get("line_spacing")
    margins_spec = fmt_spec.get("margins_in")
    ref_hang_in = fmt_spec.get("references_hanging_indent_in")
    first_indent_in = fmt_spec.get("first_line_indent_in")
    skip_first = int(fmt_spec.get("skip_first_paragraphs") or 0)
    preserve_large_pt = float(fmt_spec.get("preserve_large_headings_pt") or 14.5)

    # Locate References / Appendix boundaries
    ref_heading_idx: Optional[int] = None
    appendix_idx: Optional[int] = None
    for idx, p_elem in enumerate(paragraphs, 1):
        txt = extract_paragraph_display_text(p_elem).strip()
        if not txt:
            continue
        if ref_heading_idx is None and REF_HEADING_RE.match(txt):
            ref_heading_idx = idx
        elif ref_heading_idx is not None and appendix_idx is None and APPENDIX_HEADING_RE.match(txt):
            appendix_idx = idx

    updated_paras = 0
    updated_runs = 0
    updated_refs = 0
    updated_sections = 0
    skipped_protected_paras = 0

    for idx, p_elem in enumerate(paragraphs, 1):
        txt = extract_paragraph_display_text(p_elem).strip()
        if not txt or idx <= skip_first:
            continue
        if _paragraph_has_protected_layout(p_elem):
            skipped_protected_paras += 1
            continue

        in_refs = (
            ref_heading_idx is not None
            and idx > ref_heading_idx
            and (appendix_idx is None or idx < appendix_idx)
        )
        para_changed = False

        if line_spacing is not None:
            ppr = _ensure_ppr(p_elem)
            sp = _insert_ppr_child(ppr, "spacing")
            sp.set(f"{W}line", str(round(float(line_spacing) * 240)))
            sp.set(f"{W}lineRule", "auto")
            para_changed = True

        if in_refs and ref_hang_in is not None:
            tw = str(round(float(ref_hang_in) * 1440))
            ppr = _ensure_ppr(p_elem)
            ind = _insert_ppr_child(ppr, "ind")
            ind.set(f"{W}left", tw)
            ind.set(f"{W}hanging", tw)
            if f"{W}firstLine" in ind.attrib:
                del ind.attrib[f"{W}firstLine"]
            updated_refs += 1
            para_changed = True
        elif (
            not in_refs
            and ref_heading_idx != idx
            and first_indent_in is not None
            and count_words(txt) >= 15
        ):
            tw = str(round(float(first_indent_in) * 1440))
            ppr = _ensure_ppr(p_elem)
            ind = _insert_ppr_child(ppr, "ind")
            if float(first_indent_in) == 0.0:
                if f"{W}firstLine" in ind.attrib:
                    del ind.attrib[f"{W}firstLine"]
            else:
                ind.set(f"{W}firstLine", tw)
                if f"{W}hanging" in ind.attrib:
                    del ind.attrib[f"{W}hanging"]
            para_changed = True

        if font_name is not None or font_size_pt is not None:
            # Update direct <w:r> and inserted <w:ins>/<w:r> (never <w:del> so Reject All preserves deleted rPr)
            target_runs: List[ET.Element] = []
            for child in list(p_elem):
                if child.tag == f"{W}r":
                    target_runs.append(child)
                elif child.tag == f"{W}ins":
                    target_runs.extend(child.findall(f"{W}r"))

            target_half_pt = str(round(float(font_size_pt) * 2)) if font_size_pt is not None else None
            preserve_half_pt = round(preserve_large_pt * 2)

            for r_elem in target_runs:
                if r_elem.find(f"{W}drawing") is not None or r_elem.find(f"{W}fldChar") is not None:
                    continue
                rpr = _ensure_rpr(r_elem)
                run_changed = False
                if font_name is not None:
                    rf = _insert_rpr_child(rpr, "rFonts")
                    for theme_attr in ("asciiTheme", "hAnsiTheme", "cstheme", "csTheme", "eastAsiaTheme"):
                        if f"{W}{theme_attr}" in rf.attrib:
                            del rf.attrib[f"{W}{theme_attr}"]
                    rf.set(f"{W}ascii", str(font_name))
                    rf.set(f"{W}hAnsi", str(font_name))
                    rf.set(f"{W}cs", str(font_name))
                    run_changed = True
                if target_half_pt is not None:
                    cur_sz = rpr.find(f"{W}sz")
                    cur_val = int(cur_sz.get(f"{W}val")) if (cur_sz is not None and (cur_sz.get(f"{W}val") or "").isdigit()) else None
                    if cur_val is None or cur_val < preserve_half_pt:
                        sz_el = _insert_rpr_child(rpr, "sz")
                        sz_el.set(f"{W}val", target_half_pt)
                        szcs_el = _insert_rpr_child(rpr, "szCs")
                        szcs_el.set(f"{W}val", target_half_pt)
                        run_changed = True
                if run_changed:
                    updated_runs += 1
                    para_changed = True

        if para_changed:
            updated_paras += 1

    if margins_spec is not None:
        if isinstance(margins_spec, (int, float)):
            m_dict = {s: float(margins_spec) for s in ("top", "bottom", "left", "right")}
        else:
            m_dict = {s: float(margins_spec[s]) for s in ("top", "bottom", "left", "right") if s in margins_spec and margins_spec[s] is not None}
        for sect_pr in doc_root.iter(f"{W}sectPr"):
            pg_mar = sect_pr.find(f"{W}pgMar")
            if pg_mar is None:
                pg_mar = ET.SubElement(sect_pr, f"{W}pgMar")
            for side, val_in in m_dict.items():
                pg_mar.set(f"{W}{side}", str(round(val_in * 1440)))
            updated_sections += 1

    applied_parts = []
    if font_name:
        applied_parts.append(f"字体={font_name}")
    if font_size_pt is not None:
        applied_parts.append(f"字号={font_size_pt}pt")
    if line_spacing is not None:
        applied_parts.append(f"行距={line_spacing}倍")
    if margins_spec is not None:
        applied_parts.append(f"页边距={margins_spec}英寸")
    if ref_hang_in is not None and updated_refs > 0:
        applied_parts.append(f"参考文献悬挂缩进={ref_hang_in}英寸({updated_refs}条)")
    if first_indent_in is not None:
        applied_parts.append(f"正文首行缩进={first_indent_in}英寸")

    return {
        "applied": True,
        "summary_text": " · ".join(applied_parts) if applied_parts else "未改动排版",
        "updated_paragraphs": updated_paras,
        "updated_runs": updated_runs,
        "updated_references": updated_refs,
        "updated_sections": updated_sections,
        "skipped_protected_paragraphs": skipped_protected_paras,
    }


# ---------------------------------------------------------------------------
# Dump Mode & Validation Schema
# ---------------------------------------------------------------------------

def run_dump_mode(in_path: Path) -> int:
    """Export numbered body paragraphs so the agent can reference exact paragraph_index."""
    with tempfile.TemporaryDirectory() as tmpdir:
        source_docx = in_path
        if in_path.suffix.lower() != ".docx":
            source_docx = Path(tmpdir) / "source.docx"
            create_minimal_docx_from_text(in_path, source_docx)

        sha256 = hashlib.sha256(in_path.read_bytes()).hexdigest()[:16]
        with zipfile.ZipFile(source_docx, "r") as zf:
            doc_bytes = zf.read("word/document.xml")
            styles_bytes = zf.read("word/styles.xml") if "word/styles.xml" in zf.namelist() else None

        register_xml_namespaces(doc_bytes)
        doc_root = ET.fromstring(doc_bytes)
        paragraphs, skipped_blocks = get_top_level_body_elements(doc_root)
        current_fmt = inspect_current_formatting(doc_root, paragraphs, styles_bytes=styles_bytes)

        out_paras = []
        total_words = 0
        for idx, p_elem in enumerate(paragraphs, 1):
            full_text = extract_paragraph_display_text(p_elem).strip()
            if not full_text:
                continue
            segs, flags = get_safe_editable_segments(p_elem)
            editable_text = " | ".join(
                "".join(t for _, t in s) for s in segs if "".join(t for _, t in s).strip()
            )
            wc = count_words(full_text)
            total_words += wc
            out_paras.append(
                {
                    "paragraph_index": idx,
                    "word_count": wc,
                    "protected_flags": flags,
                    "text": full_text,
                    "editable_preview": editable_text if flags else None,
                }
            )

        dump_obj = {
            "source_file": str(in_path),
            "source_sha256_prefix": sha256,
            "total_body_paragraphs": len(paragraphs),
            "non_empty_paragraphs": len(out_paras),
            "total_body_words": total_words,
            "current_formatting": current_fmt,
            "skipped_non_paragraph_blocks": skipped_blocks,
            "paragraphs": out_paras,
        }
        print(json.dumps(dump_obj, ensure_ascii=False, indent=2))
        return 0


def validate_revisions_schema(payload: Dict) -> List[str]:
    errors: List[str] = []
    if not isinstance(payload, dict):
        return ["Revisions JSON root must be an object."]
    revs = payload.get("revisions")
    fmt_spec = payload.get("formatting")
    if fmt_spec is not None and not isinstance(fmt_spec, dict):
        errors.append("'formatting' must be a JSON object when provided.")
    has_fmt = isinstance(fmt_spec, dict) and any(v is not None for v in fmt_spec.values())
    if not isinstance(revs, list) or (len(revs) == 0 and not has_fmt):
        return errors + ["'revisions' must be a non-empty list (unless a non-empty 'formatting' object is provided)."]
    if has_fmt:
        for num_key, lo, hi in [
            ("font_size_pt", 8, 24),
            ("line_spacing", 1.0, 3.0),
            ("references_hanging_indent_in", 0.1, 1.5),
            ("first_line_indent_in", 0.0, 1.5),
            ("preserve_large_headings_pt", 10.0, 48.0),
        ]:
            val = fmt_spec.get(num_key)
            if val is not None and (not isinstance(val, (int, float)) or not (lo <= float(val) <= hi)):
                errors.append(f"formatting.{num_key} must be a number between {lo} and {hi}.")
        m_val = fmt_spec.get("margins_in")
        if m_val is not None:
            if isinstance(m_val, (int, float)):
                if not (0.4 <= float(m_val) <= 2.5):
                    errors.append("formatting.margins_in must be between 0.4 and 2.5 inches.")
            elif isinstance(m_val, dict):
                for s, sv in m_val.items():
                    if s not in ("top", "bottom", "left", "right"):
                        errors.append(f"formatting.margins_in has unknown side {s!r}.")
                    elif sv is not None and (not isinstance(sv, (int, float)) or not (0.4 <= float(sv) <= 2.5)):
                        errors.append(f"formatting.margins_in.{s} must be between 0.4 and 2.5 inches.")
            else:
                errors.append("formatting.margins_in must be a number or {top,bottom,left,right} object.")

    for i, item in enumerate(revs, 1):
        if not isinstance(item, dict):
            errors.append(f"Item #{i}: must be a JSON object.")
            continue
        action = item.get("action")
        if action not in ("replace", "delete", "comment_only"):
            errors.append(
                f"Item #{i}: 'action' must be one of 'replace', 'delete', 'comment_only' (got {action!r})."
            )
        p_idx = item.get("paragraph_index")
        if not isinstance(p_idx, int) or p_idx < 1:
            errors.append(
                f"Item #{i}: 'paragraph_index' must be a positive integer (>= 1) matching --dump output."
            )
        orig = item.get("original")
        if not isinstance(orig, str) or not orig.strip():
            errors.append(f"Item #{i}: 'original' must be a non-empty string.")
        if action == "replace":
            rev = item.get("revised")
            if not isinstance(rev, str) or not rev.strip():
                errors.append(
                    f"Item #{i}: action='replace' requires a non-empty 'revised' string (use action='delete' to delete text)."
                )
            elif rev == orig:
                errors.append(f"Item #{i}: 'revised' is identical to 'original'.")
        if action == "comment_only":
            com = item.get("comment")
            if not isinstance(com, str) or not com.strip():
                errors.append(f"Item #{i}: action='comment_only' requires a non-empty 'comment'.")
    return errors


def write_markdown_summary(
    report_path: Path,
    payload: Dict,
    results: List[Dict],
    para_stats: List[Dict],
    skipped_blocks: List[str],
    total_words: int,
    changed_words: int,
    edit_ratio_pct: float,
    formatting_report: Optional[Dict] = None,
) -> None:
    summary = payload.get("summary", {})
    lines = [
        "# Rubric 审阅与词级改动核验报告",
        "",
        "## 一、词级改动量与覆盖统计（供人工复核，不作为检测保证）",
        "",
        f"- **正文总词数**：`{total_words}` words",
        f"- **词级变动量**：`{changed_words}` words（全篇占比 **`{edit_ratio_pct:.2f}%`**）",
        f"- **已写入 Word 原生修订/批注**：`{sum(1 for r in results if r['status'] == 'applied')} / {len(results)}` 条",
    ]
    if formatting_report and formatting_report.get("applied"):
        lines.append(
            f"- **已按 Brief 统一排版（改 0 词，不增加 AI 率）**：{formatting_report['summary_text']}（处理 `{formatting_report['updated_paragraphs']}` 段正文，受保护跳过 `{formatting_report['skipped_protected_paragraphs']}` 段）"
        )
    if summary.get("rubric_source"):
        lines.append(f"- **评分依据**：{summary['rubric_source']}")
    if summary.get("notes"):
        lines.append(f"- **审阅说明**：{summary['notes']}")
    if skipped_blocks:
        lines.append(f"- **受保护未改写区域**：{'; '.join(skipped_blocks)}")

    # Top 3 most-edited paragraphs
    edited_paras = [p for p in para_stats if p["changed_words"] > 0]
    edited_paras.sort(key=lambda x: x["para_edit_pct"], reverse=True)
    if edited_paras:
        lines.extend(["", "### 改动最密集段落（建议优先人工复核）", ""])
        for p in edited_paras[:3]:
            lines.append(
                f"- **`[P{p['paragraph_index']:02d}]`**：变动 `{p['changed_words']} / {p['word_count']}` words（该段占比 **`{p['para_edit_pct']:.1f}%`**）"
            )

    # Semantic sensitivity alerts
    alert_items = [r for r in results if r.get("semantic_alerts")]
    if alert_items:
        lines.extend(["", "### 语义与数据核验提醒（务必人工确认）", ""])
        for r in alert_items:
            lines.append(
                f"- **条目 #{r['index']} (`[P{r['paragraph_index']:02d}]`)**：{'; '.join(r['semantic_alerts'])}"
            )

    lines.extend(
        [
            "",
            "## 二、逐条修订与教授批注清单",
            "",
            "| # | 段落 | 动作 | 状态 | Rubric 维度 | 原文（删/锚点） | 修订（改） | 教授批注 |",
            "|---|---|---|---|---|---|---|---|",
        ]
    )
    for r in results:
        orig_c = r["original"].replace("|", "\\|").replace("\n", " ")
        rev_c = (r["revised"] or "—").replace("|", "\\|").replace("\n", " ")
        com_c = r["comment"].replace("|", "\\|").replace("\n", " ")
        crit_c = r["criterion"].replace("|", "\\|")
        lines.append(
            f"| {r['index']} | `P{r['paragraph_index']:02d}` | `{r['action']}` | {r['status']} | {crit_c} | `{orig_c}` | `{rev_c}` | {com_c} |"
        )

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Main Apply Pipeline (Validate All Before Mutating -> Atomic Publish)
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Dump paragraphs or apply surgical Word Track Changes + Rubric sidebar comments."
    )
    parser.add_argument("--input", required=True, help="Source .docx, .txt, or .md path")
    parser.add_argument(
        "--dump",
        action="store_true",
        help="Dump numbered body paragraphs ([P01], [P02], ...) as JSON and exit",
    )
    parser.add_argument("--revisions", default="", help="Path to revisions JSON file")
    parser.add_argument("--output", default="", help="Path to output reviewed .docx file")
    parser.add_argument("--report", default="", help="Optional Markdown summary report path")
    parser.add_argument("--author", default="", help="Override Track Changes author name")
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        help="Still write output .docx if some items fail matching (default: fail-closed, no output written on error)",
    )
    args = parser.parse_args()

    in_path = Path(args.input)
    if not in_path.exists():
        print(f"ERROR: Input file not found: {in_path}", file=sys.stderr)
        return 1

    if args.dump:
        return run_dump_mode(in_path)

    if not args.revisions or not args.output:
        print("ERROR: --revisions and --output are required unless --dump is set.", file=sys.stderr)
        return 1

    rev_path = Path(args.revisions)
    out_path = Path(args.output)
    rep_path = Path(args.report) if args.report else None

    if not rev_path.exists():
        print(f"ERROR: Revisions JSON not found: {rev_path}", file=sys.stderr)
        return 1

    # Path collision guard
    resolved_paths = [in_path.resolve(), rev_path.resolve(), out_path.resolve()]
    if rep_path:
        resolved_paths.append(rep_path.resolve())
    if len(set(resolved_paths)) != len(resolved_paths):
        print("ERROR: Input, revisions, output, and report paths must be distinct.", file=sys.stderr)
        return 1

    try:
        payload = json.loads(rev_path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        print(f"ERROR: Invalid JSON in {rev_path}: {exc}", file=sys.stderr)
        return 1

    schema_errors = validate_revisions_schema(payload)
    if schema_errors:
        print(json.dumps({"schema_errors": schema_errors}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1

    revisions_list = payload["revisions"]
    author = args.author or payload.get("author") or "Roy学长 · Rubric教授审阅"
    initials = "Roy"
    iso_date = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_dir = Path(tmpdir)
        source_docx = in_path
        if in_path.suffix.lower() != ".docx":
            source_docx = tmp_dir / "source_from_text.docx"
            create_minimal_docx_from_text(in_path, source_docx)

        with zipfile.ZipFile(source_docx, "r") as zin:
            files_map: Dict[str, bytes] = {n: zin.read(n) for n in zin.namelist()}

        if "word/document.xml" not in files_map:
            print("ERROR: Invalid .docx (missing word/document.xml).", file=sys.stderr)
            return 1

        doc_bytes = files_map["word/document.xml"]
        doc_orig_xmlns = register_xml_namespaces(doc_bytes)
        doc_root = ET.fromstring(doc_bytes)
        paragraphs, skipped_blocks = get_top_level_body_elements(doc_root)

        # Precompute paragraph word counts and safe editable segments on pristine snapshot
        para_word_counts: Dict[int, int] = {}
        para_segments: Dict[int, List[List[Tuple[ET.Element, str]]]] = {}
        para_flags: Dict[int, List[str]] = {}
        total_words = 0
        for p_idx, p_elem in enumerate(paragraphs, 1):
            wc = count_words(extract_paragraph_display_text(p_elem))
            para_word_counts[p_idx] = wc
            total_words += wc
            segs, flags = get_safe_editable_segments(p_elem)
            para_segments[p_idx] = segs
            para_flags[p_idx] = flags

        # Phase 1: Validate & locate EVERY revision against pristine snapshot before mutating anything
        planned_by_seg: Dict[Tuple[int, int], List[Dict]] = {}
        results: List[Dict] = []
        validation_failures: List[Dict] = []

        for idx, item in enumerate(revisions_list, 1):
            p_idx = item["paragraph_index"]
            action = item["action"]
            orig = item["original"]
            rev = item.get("revised", "") if action == "replace" else ""
            criterion = item.get("criterion", "Rubric 批注")
            severity = item.get("severity", "high")
            comment_body = item.get("comment", "")
            ctx_b = item.get("context_before", "")
            ctx_a = item.get("context_after", "")

            rec = {
                "index": idx,
                "paragraph_index": p_idx,
                "action": action,
                "original": orig,
                "revised": rev,
                "criterion": criterion,
                "severity": severity,
                "comment": comment_body,
                "status": "pending",
                "error": "",
                "word_delta": 0,
                "mixed_style_notice": False,
                "semantic_alerts": [],
            }
            results.append(rec)

            if p_idx > len(paragraphs):
                rec["status"] = "failed"
                rec["error"] = f"paragraph_index {p_idx} out of range (max {len(paragraphs)})."
                validation_failures.append(rec)
                continue

            segs = para_segments[p_idx]
            candidates: List[Tuple[int, int, int, str]] = []  # (seg_idx, s, e, mode)
            for s_idx, seg in enumerate(segs):
                seg_text = "".join(t for _, t in seg)
                hits = find_all_matches_in_text(seg_text, orig)
                hits = filter_by_context(seg_text, hits, ctx_b, ctx_a)
                for hs, he, mode in hits:
                    candidates.append((s_idx, hs, he, mode))

            # Prefer exact matches globally within the paragraph if both exact and normalized exist
            exact_cands = [c for c in candidates if c[3] == "exact"]
            if exact_cands:
                candidates = exact_cands

            if len(candidates) == 0:
                rec["status"] = "failed"
                flag_hint = f" (protected nodes in paragraph: {para_flags[p_idx]})" if para_flags[p_idx] else ""
                rec["error"] = f"Target text not found in editable spans of P{p_idx:02d}{flag_hint}."
                validation_failures.append(rec)
                continue

            if len(candidates) > 1:
                rec["status"] = "failed"
                rec["error"] = (
                    f"Ambiguous match ({len(candidates)} occurrences in P{p_idx:02d}); "
                    "add context_before/context_after or lengthen 'original'."
                )
                validation_failures.append(rec)
                continue

            seg_idx, hs, he, _ = candidates[0]
            planned_by_seg.setdefault((p_idx, seg_idx), []).append(
                {"rec": rec, "start": hs, "end": he}
            )

        # Overlap check inside each segment
        for (p_idx, seg_idx), plan_items in list(planned_by_seg.items()):
            plan_items.sort(key=lambda x: x["start"])
            clean_items: List[Dict] = []
            prev_end = -1
            for pi in plan_items:
                if pi["start"] < prev_end:
                    pi["rec"]["status"] = "failed"
                    pi["rec"]["error"] = f"Overlapping edit span inside P{p_idx:02d}."
                    validation_failures.append(pi["rec"])
                else:
                    clean_items.append(pi)
                    prev_end = pi["end"]
            planned_by_seg[(p_idx, seg_idx)] = clean_items

        if validation_failures and not args.allow_partial:
            audit_fail = {
                "published": False,
                "reason": "Fail-closed validation aborted: fix failed/ambiguous/overlapping items and re-run (no corrupted .docx written).",
                "total_revisions": len(results),
                "failed_count": len(validation_failures),
                "failures": [
                    {
                        "index": r["index"],
                        "paragraph_index": r["paragraph_index"],
                        "original": r["original"],
                        "error": r["error"],
                    }
                    for r in validation_failures
                ],
            }
            print(json.dumps(audit_fail, ensure_ascii=False, indent=2))
            return 2

        # Phase 2: Resolve dynamic OPC comments part and allocate safe non-colliding IDs
        rels_bytes = files_map.get("word/_rels/document.xml.rels")
        comments_part_path, _ = resolve_comments_part_name(rels_bytes)
        if comments_part_path in files_map:
            comments_orig_xmlns = register_xml_namespaces(files_map[comments_part_path])
            comments_root = ET.fromstring(files_map[comments_part_path])
        else:
            comments_orig_xmlns = {"w": W_NS, "r": R_NS, "mc": MC_NS}
            comments_root = ET.Element(f"{W}comments")

        max_cid, max_rid = find_max_existing_ids(doc_root, comments_root)
        next_cid = max_cid + 1
        next_rid = max_rid + 1

        # Phase 3: Apply edits per segment in a single atomic pass
        para_changed_words: Dict[int, int] = {}
        total_changed_words = 0

        for (p_idx, seg_idx), plan_items in planned_by_seg.items():
            if not plan_items:
                continue
            p_elem = paragraphs[p_idx - 1]
            seg = para_segments[p_idx][seg_idx]
            applied_meta, next_cid, next_rid = apply_segment_edits_batch(
                p_elem=p_elem,
                seg=seg,
                plan_items=plan_items,
                next_cid=next_cid,
                next_rid=next_rid,
                author=author,
                iso_date=iso_date,
            )
            for rec, actual_matched, has_mixed, cid in applied_meta:
                append_comment_element(
                    comments_root=comments_root,
                    comment_id=cid,
                    author=author,
                    initials=initials,
                    iso_date=iso_date,
                    criterion=rec["criterion"],
                    action=rec["action"],
                    severity=rec["severity"],
                    body_text=rec["comment"],
                )
                delta = (
                    0
                    if rec["action"] == "comment_only"
                    else compute_edit_word_delta(actual_matched, rec["revised"])
                )
                rec["status"] = "applied"
                rec["word_delta"] = delta
                rec["mixed_style_notice"] = has_mixed
                rec["semantic_alerts"] = detect_semantic_alerts(
                    actual_matched, rec["revised"], rec["action"]
                )
                para_changed_words[p_idx] = para_changed_words.get(p_idx, 0) + delta
                total_changed_words += delta

        # Phase 3B: Optional Brief-aligned safe formatting (zero text words modified)
        fmt_spec = payload.get("formatting")
        formatting_report: Optional[Dict] = None
        if isinstance(fmt_spec, dict) and any(v is not None for v in fmt_spec.values()):
            formatting_report = apply_safe_formatting(doc_root, paragraphs, fmt_spec)

        # Phase 4: Serialize with preserved namespaces + MC validation -> write to temp -> atomic publish
        register_xml_namespaces(doc_bytes)
        files_map["word/document.xml"] = serialize_preserving_xmlns(doc_root, doc_orig_xmlns)

        comments_written = (next_cid > max_cid + 1)
        if comments_written or comments_part_path in files_map:
            register_xml_namespaces(
                files_map.get(comments_part_path, f'<w:comments xmlns:w="{W_NS}"/>'.encode("utf-8"))
            )
            files_map[comments_part_path] = serialize_preserving_xmlns(
                comments_root, comments_orig_xmlns
            )
            if "[Content_Types].xml" in files_map:
                files_map["[Content_Types].xml"] = ensure_comments_content_type(
                    files_map["[Content_Types].xml"], comments_part_path
                )
            files_map["word/_rels/document.xml.rels"] = ensure_comments_relationship(
                rels_bytes, comments_part_path
            )

        staged_docx = tmp_dir / "staged_output.docx"
        with zipfile.ZipFile(staged_docx, "w", zipfile.ZIP_DEFLATED) as zout:
            for name, data in files_map.items():
                zout.writestr(name, data)

        # Final archive integrity self-check before publishing
        with zipfile.ZipFile(staged_docx, "r") as zchk:
            if zchk.testzip() is not None:
                raise RuntimeError("ZIP CRC integrity check failed on staged output.")
            validate_mc_prefixes(zchk.read("word/document.xml").decode("utf-8"))
            if comments_written or comments_part_path in files_map:
                ET.fromstring(zchk.read(comments_part_path))

        out_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(staged_docx, out_path)

        edit_ratio_pct = (
            (total_changed_words / total_words * 100.0) if total_words > 0 else 0.0
        )

        para_stats = []
        for p_idx, wc in para_word_counts.items():
            cw = para_changed_words.get(p_idx, 0)
            if wc > 0:
                para_stats.append(
                    {
                        "paragraph_index": p_idx,
                        "word_count": wc,
                        "changed_words": cw,
                        "para_edit_pct": round((cw / wc * 100.0), 1),
                    }
                )

        if rep_path:
            write_markdown_summary(
                rep_path,
                payload,
                results,
                para_stats,
                skipped_blocks,
                total_words,
                total_changed_words,
                edit_ratio_pct,
                formatting_report=formatting_report,
            )

        top_dense = sorted(
            [p for p in para_stats if p["changed_words"] > 0],
            key=lambda x: x["para_edit_pct"],
            reverse=True,
        )[:3]

        audit = {
            "published": True,
            "output_docx": str(out_path),
            "comments_part": comments_part_path if (comments_written or comments_part_path in files_map) else None,
            "total_revisions": len(results),
            "applied_revisions": sum(1 for r in results if r["status"] == "applied"),
            "failed_revisions": len(validation_failures),
            "original_body_words": total_words,
            "changed_word_count": total_changed_words,
            "word_edit_share_pct": round(edit_ratio_pct, 2),
            "formatting_applied": formatting_report,
            "most_edited_paragraphs": top_dense,
            "semantic_alerts": [
                {
                    "index": r["index"],
                    "paragraph_index": r["paragraph_index"],
                    "alerts": r["semantic_alerts"],
                }
                for r in results
                if r["semantic_alerts"]
            ],
            "mixed_style_notices": [
                r["index"] for r in results if r["mixed_style_notice"]
            ],
            "skipped_non_paragraph_blocks": skipped_blocks,
        }
        print(json.dumps(audit, ensure_ascii=False, indent=2))
        return 0 if not validation_failures else 2


if __name__ == "__main__":
    sys.exit(main())
