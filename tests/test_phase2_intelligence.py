"""
Unit Tests for Phase 2 Upgrades:
- Local Studio 5000 Help & Instruction Lookup (including live installed v38/v39 check if present)
- Studio 5000 Tag CSV & I/O Map Analyzer
- L5XBuilder.build_udt_envelope with BIT overlays
"""

import os
import pytest
from studio5000_live_mcp.help_index import Studio5000HelpIndex
from studio5000_live_mcp.csv_analyzer import analyze_tag_csv
from studio5000_live_mcp.l5x_builder import L5XBuilder
from studio5000_live_mcp.server import (
    search_instruction_help,
    get_instruction_help,
    parse_tag_csv,
    build_udt_l5x,
)


def test_help_index_mock_directory(tmp_path):
    help_root = tmp_path / "rs5000"
    idx_dir = help_root / "oxygen-webhelp" / "app" / "search" / "index"
    topic_dir = help_root / "help" / "clinset" / "timer"
    idx_dir.mkdir(parents=True)
    topic_dir.mkdir(parents=True)

    (topic_dir / "ton.html").write_text(
        "<html><head><style>body{}</style></head>"
        "<body><h1>Timer On Delay (TON)</h1><p>Counts time-base intervals when enabled.</p></body></html>",
        encoding="utf-8",
    )
    (idx_dir / "htmlFileInfoList.js").write_text(
        'var htmlFileInfoList = ["help/clinset/timer/ton.html@@@Timer On Delay (TON)@@@Non-retentive timer instruction."];',
        encoding="utf-8",
    )

    res = search_instruction_help("TON", doc_root=str(help_root))
    assert res["status"] == "success"
    assert res["match_count"] == 1
    assert res["results"][0]["title"] == "Timer On Delay (TON)"

    assert search_instruction_help("", category="bit", doc_root=str(help_root))["results"] == []
    timer_topics = search_instruction_help("", category="timer", doc_root=str(help_root))
    assert timer_topics["results"] == timer_topics["matches"] == res["results"]

    topic = get_instruction_help("TON", doc_root=str(help_root))
    assert topic["status"] == "success"
    assert "Counts time-base intervals when enabled." in topic["content"]
    assert "body{}" not in topic["content"]


def test_help_index_installed_studio5000_if_present():
    idx = Studio5000HelpIndex()
    root = idx.discover_help_root()
    if not root:
        pytest.skip("Studio 5000 local HTML help not installed in this environment")
    res = idx.search("TON", max_results=5)
    assert res["status"] == "success"
    assert res["total_indexed"] > 100
    assert res["match_count"] >= 1


def test_parse_tag_csv_categorizes_and_maps_io(tmp_path):
    csv_file = tmp_path / "tags_export.csv"
    csv_file.write_text(
        "remark,CSV-Import-Export\n"
        "remark,Date = Thu Nov 13 2026\n"
        "TYPE,SCOPE,NAME,DESCRIPTION,DATATYPE,SPECIFIER,ATTRIBUTES\n"
        'TAG,,Safety_Estop_OK,"Main E-Stop Healthy",BOOL,,\n'
        'TAG,,Water_VFD_Run,"Feed Pump 1 Run",BOOL,,\n'
        'ALIAS,MainProgram,DI_Tank_High,"High Level Switch",BOOL,Local:3:I.Data.0,\n'
        'TAG,MainProgram,AI_Pressure_In,"Discharge PSI",INT,Local:1:I.Ch0Data,\n'
        'COMMENT,,Water_VFD_Run,"Comment entry",,\n',
        encoding="utf-8",
    )

    res = parse_tag_csv(str(csv_file))
    assert res["status"] == "success"
    assert res["total_tags_scanned"] == 4
    assert res["comment_entries"] == 1
    assert res["category_summary"]["Safety"] == 1
    assert res["category_summary"]["Motor_VFD"] == 1

    slot_map = {(s["module"], s["slot"]): s for s in res["io_slot_map"]}
    assert ("Local", "1") in slot_map
    assert ("Local", "3") in slot_map
    assert "I" in slot_map[("Local", "3")]["directions"]

    safety_only = parse_tag_csv(str(csv_file), category_filter="Safety")
    assert safety_only["filtered_count"] == 1
    assert safety_only["tags"][0]["name"] == "Safety_Estop_OK"


def test_build_udt_l5x_with_bit_overlays(tmp_path):
    out_file = tmp_path / "UDT_VFD_CMD.L5X"
    members = [
        {"name": "Bits", "type": "DINT", "description": "Packed command word"},
        {"name": "Start", "type": "BIT", "target": "Bits", "bit_number": 0, "description": "Start bit"},
        {"name": "Stop", "type": "BIT", "target": "Bits", "bit_number": 1, "description": "Stop bit"},
        {"name": "Speed_SP", "type": "REAL", "description": "Target speed Hz"},
    ]

    res = build_udt_l5x(
        controller_name="SpectrumBrands_CPU",
        udt_name="UDT_VFD_CMD",
        members=members,
        description="VFD Command UDT with BIT overlays",
        output_path=str(out_file),
    )
    assert res["status"] == "success"
    assert res["valid"] is True
    assert res["target_type"] == "DataType"
    assert os.path.exists(out_file)

    content = out_file.read_text(encoding="utf-8")
    assert 'TargetType="DataType"' in content
    assert '<DataType Use="Target" Name="UDT_VFD_CMD"' in content
    assert 'Target="Bits" BitNumber="0"' in content
    assert 'Target="Bits" BitNumber="1"' in content
