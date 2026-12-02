"""
Unit Tests for Phase 3 Upgrades:
- Optional PDF Technical Drawing & Equipment Tag Extractor (mocked fitz + missing dependency handling)
- Updated MCP server instructions & metadata
"""

from types import SimpleNamespace
import studio5000_live_mcp.pdf_analyzer as pdf_analyzer
from studio5000_live_mcp.server import mcp, parse_pdf_drawing


def test_parse_pdf_drawing_missing_pymupdf_returns_shielded_error(monkeypatch, tmp_path):
    dummy_pdf = tmp_path / "schematic.pdf"
    dummy_pdf.write_bytes(b"%PDF-1.4")

    monkeypatch.setattr(pdf_analyzer, "PYMUPDF_AVAILABLE", False)
    res = parse_pdf_drawing(str(dummy_pdf))
    assert res["status"] == "INTERNAL_ERROR"
    assert "PyMuPDF" in res["error"]


def test_parse_pdf_drawing_extracts_tags_and_classifies_pages(monkeypatch, tmp_path):
    dummy_pdf = tmp_path / "plant_drawings.pdf"
    dummy_pdf.write_bytes(b"%PDF-1.4")

    class FakePage:
        def __init__(self, text):
            self._text = text

        def get_text(self, mode="text"):
            return self._text

    class FakeDoc:
        def __init__(self, pages):
            self._pages = pages

        def __len__(self):
            return len(self._pages)

        def __getitem__(self, idx):
            return self._pages[idx]

        def close(self):
            pass

    pages = [
        FakePage("ELECTRICAL SCHEMATIC 480VAC MCC VFD01 M001 12AWG REV 2"),
        FakePage("P&ID PROCESS PIPING TANK LEVEL LT-101 CONTROL VALVE CV-001"),
    ]
    fake_fitz = SimpleNamespace(open=lambda path: FakeDoc(pages))

    monkeypatch.setattr(pdf_analyzer, "PYMUPDF_AVAILABLE", True)
    monkeypatch.setattr(pdf_analyzer, "fitz", fake_fitz)

    res = parse_pdf_drawing(str(dummy_pdf))
    assert res["status"] == "success"
    assert res["total_pages"] == 2
    assert res["drawing_type_summary"]["electrical"] == 1
    assert res["drawing_type_summary"]["pid"] == 1
    assert "VFD01" in res["equipment_index"]
    assert "M001" in res["equipment_index"]
    assert "LT-101" in res["equipment_index"]
    assert "CV-001" in res["equipment_index"]
    # Stopwords must be excluded
    assert "AWG" not in res["equipment_index"]
    assert "REV" not in res["equipment_index"]

    filtered = parse_pdf_drawing(str(dummy_pdf), equipment_filter="LT-101")
    assert filtered["matched_page_count"] == 1
    assert filtered["pages"][0]["page"] == 2


def test_server_instructions_updated():
    assert "cross-reference" in mcp.instructions.lower()
    assert "studio 5000 help" in mcp.instructions.lower()
    assert "pdf" in mcp.instructions.lower()
