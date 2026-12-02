"""
Studio 5000 Tag CSV & I/O Map Analyzer.

Parses Rockwell Studio 5000 Tag CSV exports (handling Rockwell's metadata preamble
before `TYPE,SCOPE,NAME,...`), categorizes tags by industrial domain, and maps
physical rack/slot I/O usage.
"""

import csv
import io
import os
import re
from typing import Dict, List, Optional, Any


_IO_PATTERN = re.compile(r"\b([A-Za-z0-9_]+):(\d+):([IOC])\b", re.IGNORECASE)

_CATEGORY_RULES = [
    ("Safety", re.compile(r"(?:^|[^a-z0-9])safety|safety_|estop|e_stop|light_curtain|guard", re.IGNORECASE)),
    ("Motor_VFD", re.compile(r"vfd|motor|pump|drive|conveyor|fan|agitator|powerflex", re.IGNORECASE)),
    ("Valve", re.compile(r"valve|vlv|solenoid|damper|gate|actuator", re.IGNORECASE)),
    ("Flow_Meter", re.compile(r"flow|flowmeter|promass|totalizer|coriolis|gpm", re.IGNORECASE)),
    ("Analog_IO", re.compile(r"ai_|ao_|analog|level|pressure|temp|rtd|thermo|psi|scale|4_20", re.IGNORECASE)),
    ("Digital_IO", re.compile(r"di_|do_|pushbutton|pb_|limit_sw|prox|photoeye|pe_|selector", re.IGNORECASE)),
    ("Alarm_Fault", re.compile(r"alarm|fault|trip|warn|interlock|permissive", re.IGNORECASE)),
]


def _categorize_tag(name: str, desc: str, dtype: str, specifier: str) -> str:
    dtype_u = dtype.upper()
    if dtype_u in ("TIMER", "COUNTER"):
        return "Timer_Counter"
    if dtype_u in ("PID", "PIDE"):
        return "Process_Control"

    haystack = f"{name} {desc} {specifier}"
    for cat, pat in _CATEGORY_RULES:
        if pat.search(haystack):
            return cat

    if _IO_PATTERN.search(specifier or name):
        return "Hardware_IO"
    return "General"


def analyze_tag_csv(
    csv_path: str,
    category_filter: str = "",
    scope_filter: str = "",
    max_tags: int = 100,
) -> Dict[str, Any]:
    """
    Parses a Studio 5000 Tag CSV export and returns categorized tags and rack/slot I/O map.
    """
    abs_path = os.path.abspath(csv_path)
    if not os.path.exists(abs_path):
        raise FileNotFoundError(f"CSV file not found: {abs_path}")

    with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.read().splitlines()

    header_idx = None
    for idx, line in enumerate(lines):
        if line.strip().upper().startswith("TYPE,SCOPE,NAME"):
            header_idx = idx
            break

    if header_idx is None:
        raise ValueError("Invalid Studio 5000 CSV: header 'TYPE,SCOPE,NAME' not found.")

    reader = csv.DictReader(io.StringIO("\n".join(lines[header_idx:])))

    tags: List[Dict[str, Any]] = []
    comments: Dict[str, str] = {}
    category_counts: Dict[str, int] = {}
    io_slots: Dict[str, Dict[str, Any]] = {}

    norm_cat = category_filter.strip().lower()
    norm_scope = scope_filter.strip().lower()

    for row in reader:
        row_type = (row.get("TYPE") or "").strip().upper()
        scope = (row.get("SCOPE") or "").strip() or "Controller"
        name = (row.get("NAME") or "").strip()
        desc = (row.get("DESCRIPTION") or "").strip()
        dtype = (row.get("DATATYPE") or "").strip()
        specifier = (row.get("SPECIFIER") or "").strip()

        if not name:
            continue

        if row_type == "COMMENT":
            if desc:
                comments[name] = desc
            continue

        if row_type not in ("TAG", "ALIAS", ""):
            continue

        cat = _categorize_tag(name, desc, dtype, specifier)
        category_counts[cat] = category_counts.get(cat, 0) + 1

        # Map physical I/O slots
        io_match = _IO_PATTERN.search(specifier or name)
        if io_match:
            mod, slot, direction = io_match.group(1), io_match.group(2), io_match.group(3).upper()
            slot_key = f"{mod}:{slot}"
            slot_info = io_slots.setdefault(slot_key, {
                "module": mod,
                "slot": slot,
                "directions": set(),
                "tag_count": 0,
            })
            slot_info["directions"].add(direction)
            slot_info["tag_count"] += 1

        if norm_cat and cat.lower() != norm_cat:
            continue
        if norm_scope and scope.lower() != norm_scope:
            continue

        entry: Dict[str, Any] = {
            "name": name,
            "scope": scope,
            "type": row_type or "TAG",
            "data_type": dtype,
            "category": cat,
        }
        if specifier:
            entry["specifier"] = specifier
        if desc:
            entry["description"] = desc
        tags.append(entry)

    io_map = [
        {
            "module": info["module"],
            "slot": info["slot"],
            "directions": sorted(info["directions"]),
            "tag_count": info["tag_count"],
        }
        for _, info in sorted(io_slots.items())
    ]

    return {
        "status": "success",
        "file_path": abs_path,
        "total_tags_scanned": sum(category_counts.values()),
        "comment_entries": len(comments),
        "category_summary": category_counts,
        "io_slot_map": io_map,
        "filtered_count": len(tags),
        "truncated": len(tags) > max_tags,
        "tags": tags[:max_tags],
    }
