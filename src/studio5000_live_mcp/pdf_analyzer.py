"""
Optional PDF Technical Drawing & Equipment Tag Extractor.

Extracts text, classifies engineering drawing types (Electrical, P&ID, Logic, Layout),
and indexes industrial equipment tags (e.g. M001, VFD01, CV-001, LT-101) from
AutoCAD Electrical / P&ID PDF exports.

Requires optional dependency `PyMuPDF` (`pip install -e ".[pdf]"`).
"""

import os
import re
from typing import Dict, List, Optional, Set, Any

try:
    import pymupdf as fitz
except ImportError:
    try:
        import fitz  # PyMuPDF 1.24 releases with the original module name
    except ImportError:
        fitz = None  # type: ignore[assignment]

PYMUPDF_AVAILABLE = fitz is not None


_EQUIPMENT_TAG_PATTERNS = [
    re.compile(r"\b[A-Z]{1,4}[-_]\d{1,4}[A-Z]?\b"),   # CV-001, LT-101, VFD_01
    re.compile(r"\b[A-Z]{1,4}\d{2,4}[A-Z]?\b"),       # M001, VFD01, PLC01
]

_TAG_STOPWORDS: Set[str] = {
    "AWG", "VAC", "VDC", "AMP", "AMPS", "RPM", "HZ", "REV", "DWG", "FIG",
    "ISO", "ANSI", "NEMA", "IEEE", "IEC", "UL", "CSA", "NFPA", "OSHA",
    "PAGE", "SHEET", "ZONE", "LINE", "WIRE", "TERM", "PIN", "SLOT",
}

_DRAWING_TYPE_PATTERNS = {
    "electrical": re.compile(r"\b(electrical|schematic|motor|mcc|starter|vfd|drive|power|24vdc|120vac|480vac|breaker|fuse|relay)\b", re.IGNORECASE),
    "pid": re.compile(r"\b(p&id|piping|instrumentation|flowmeter|valve|pump|tank|vessel|transmitter|solenoid)\b", re.IGNORECASE),
    "logic": re.compile(r"\b(ladder|logic|interlock|permissive|sequence|plc|io\s*map)\b", re.IGNORECASE),
    "layout": re.compile(r"\b(panel\s*layout|enclosure|backplane|din\s*rail|cabinet|dimension)\b", re.IGNORECASE),
}


def _classify_page(text: str) -> str:
    scores = {dtype: len(pat.findall(text)) for dtype, pat in _DRAWING_TYPE_PATTERNS.items()}
    best_type, best_score = max(scores.items(), key=lambda kv: kv[1])
    return best_type if best_score > 0 else "general"


def _extract_equipment_tags(text: str) -> List[str]:
    found: Set[str] = set()
    for pat in _EQUIPMENT_TAG_PATTERNS:
        for m in pat.findall(text):
            prefix = re.split(r"[-_\d]", m)[0]
            if prefix not in _TAG_STOPWORDS:
                found.add(m)
    return sorted(found)


def parse_pdf_drawing(
    pdf_path: str,
    equipment_filter: str = "",
    max_pages: int = 50,
    snippet_chars: int = 400,
) -> Dict[str, Any]:
    """
    Parses an engineering PDF drawing set, extracting equipment tags and classifying pages.
    """
    if not PYMUPDF_AVAILABLE:
        raise RuntimeError(
            "PyMuPDF (fitz) is not installed. Install optional PDF support with: "
            "pip install PyMuPDF  (or: pip install -e \".[pdf]\")"
        )

    abs_path = os.path.abspath(pdf_path)
    if not os.path.exists(abs_path):
        raise FileNotFoundError(f"PDF file not found: {abs_path}")

    norm_filter = equipment_filter.strip().lower()
    pages_out: List[Dict[str, Any]] = []
    equipment_index: Dict[str, List[int]] = {}
    drawing_type_counts: Dict[str, int] = {}

    doc = fitz.open(abs_path)
    try:
        total_pages = len(doc)
        limit = min(total_pages, max_pages)

        for page_idx in range(limit):
            page = doc[page_idx]
            text = page.get_text("text") or ""
            page_num = page_idx + 1
            dtype = _classify_page(text)
            drawing_type_counts[dtype] = drawing_type_counts.get(dtype, 0) + 1

            tags = _extract_equipment_tags(text)
            for tag in tags:
                equipment_index.setdefault(tag, []).append(page_num)

            if norm_filter:
                matches_tag = any(norm_filter in t.lower() for t in tags)
                matches_text = norm_filter in text.lower()
                if not (matches_tag or matches_text):
                    continue

            clean_snippet = re.sub(r"\s+", " ", text).strip()[:snippet_chars]
            pages_out.append({
                "page": page_num,
                "drawing_type": dtype,
                "equipment_tags": tags[:40],
                "snippet": clean_snippet,
            })
    finally:
        doc.close()

    return {
        "status": "success",
        "file_path": abs_path,
        "total_pages": total_pages,
        "pages_scanned": limit,
        "truncated_pages": total_pages > max_pages,
        "drawing_type_summary": drawing_type_counts,
        "unique_equipment_count": len(equipment_index),
        "equipment_index": {k: v for k, v in sorted(equipment_index.items())[:100]},
        "matched_page_count": len(pages_out),
        "pages": pages_out,
    }
