"""
Cross-Reference (Xref) Engine for Offline Studio 5000 .L5X Projects.

Builds a fast symbol-to-reference index across all Programs and Add-On Instructions
(both Relay Ladder Logic RLL rungs and Structured Text ST lines), filtering out
Rockwell instruction mnemonics and ST keywords.
"""

import re
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional, Set, Tuple, Any

from .safety_validator import SafetyValidator

ST_KEYWORDS: Set[str] = {
    "IF", "THEN", "ELSE", "ELSIF", "END_IF",
    "FOR", "TO", "BY", "DO", "END_FOR",
    "WHILE", "END_WHILE", "REPEAT", "UNTIL", "END_REPEAT",
    "CASE", "OF", "END_CASE", "RETURN", "EXIT",
    "AND", "OR", "XOR", "NOT", "MOD", "TRUE", "FALSE",
    "JSR", "SBR", "RET",
}

BUILTIN_SYMBOLS: Set[str] = SafetyValidator.STANDARD_INSTRUCTIONS | ST_KEYWORDS

# Matches identifiers/dotted paths like Motor_1.Faulted or Local:1:I.Data[0]
_SYMBOL_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*(?:[:.][A-Za-z0-9_]+)*)")
# Matches RLL instruction calls like XIC( ... )
_RLL_INST_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(")
# Matches ST line comments // ... and block comments (* ... *) or /* ... */
_ST_COMMENT_LINE_RE = re.compile(r"//.*$")
_ST_COMMENT_BLOCK_RE = re.compile(r"\(\*.*?\*\)|/\*.*?\*/", re.DOTALL)


def _extract_rll_symbols(rung_text: str) -> Set[str]:
    """Extracts referenced tag symbols from an RLL NeutralText rung."""
    symbols: Set[str] = set()
    # Identify instruction mnemonics at call sites so we don't index them as tags
    inst_positions = {m.start(1): m.group(1).upper() for m in _RLL_INST_RE.finditer(rung_text)}

    for m in _SYMBOL_RE.finditer(rung_text):
        token = m.group(1)
        upper = token.upper()
        if m.start(1) in inst_positions and upper in BUILTIN_SYMBOLS:
            continue
        if upper in BUILTIN_SYMBOLS:
            continue
        symbols.add(token)
        # Also index base tag if dotted or module-scoped
        base = re.split(r"[.\[:]", token)[0]
        if base and base.upper() not in BUILTIN_SYMBOLS:
            symbols.add(base)
    return symbols


def _extract_st_symbols(line_text: str) -> Set[str]:
    """Extracts referenced tag symbols from a Structured Text (ST) line."""
    cleaned = _ST_COMMENT_BLOCK_RE.sub(" ", line_text)
    cleaned = _ST_COMMENT_LINE_RE.sub("", cleaned)
    symbols: Set[str] = set()
    for m in _SYMBOL_RE.finditer(cleaned):
        token = m.group(1)
        upper = token.upper()
        if upper in BUILTIN_SYMBOLS:
            continue
        symbols.add(token)
        base = re.split(r"[.\[:]", token)[0]
        if base and base.upper() not in BUILTIN_SYMBOLS:
            symbols.add(base)
    return symbols


def _index_routine(
    index: Dict[str, List[Dict[str, Any]]],
    routine_elem: ET.Element,
    scope_type: str,
    scope_name: str,
) -> None:
    """Indexes all RLL rungs or ST lines in a single <Routine> element."""
    r_name = routine_elem.attrib.get("Name", "")
    r_type = routine_elem.attrib.get("Type", "RLL").upper()

    if r_type == "RLL":
        rll = routine_elem.find("RLLContent")
        if rll is None:
            return
        for rung in rll.findall("Rung"):
            text_elem = rung.find("Text")
            logic = text_elem.text.strip() if text_elem is not None and text_elem.text else ""
            if not logic:
                continue
            rung_num = int(rung.attrib.get("Number", 0))
            for sym in _extract_rll_symbols(logic):
                index.setdefault(sym, []).append({
                    "scope_type": scope_type,
                    "scope_name": scope_name,
                    "routine": r_name,
                    "routine_type": "RLL",
                    "rung": rung_num,
                    "context": logic[:240],
                })
    elif r_type == "ST":
        st = routine_elem.find("STContent")
        if st is None:
            return
        for line_elem in st.findall("Line"):
            line_text = (line_elem.text or "").strip()
            if not line_text:
                continue
            line_num = int(line_elem.attrib.get("Number", 0))
            for sym in _extract_st_symbols(line_text):
                index.setdefault(sym, []).append({
                    "scope_type": scope_type,
                    "scope_name": scope_name,
                    "routine": r_name,
                    "routine_type": "ST",
                    "line": line_num,
                    "context": line_text[:240],
                })


def build_xref(root: ET.Element) -> Dict[str, List[Dict[str, Any]]]:
    """Builds a complete symbol -> references index from an L5X root Element."""
    index: Dict[str, List[Dict[str, Any]]] = {}

    for prog in root.findall(".//Program"):
        prog_name = prog.attrib.get("Name", "")
        routines_elem = prog.find("Routines")
        if routines_elem is not None:
            for rtn in routines_elem.findall("Routine"):
                _index_routine(index, rtn, "Program", prog_name)

    for aoi in root.findall(".//AddOnInstructionDefinition"):
        aoi_name = aoi.attrib.get("Name", "")
        routines_elem = aoi.find("Routines")
        if routines_elem is not None:
            for rtn in routines_elem.findall("Routine"):
                _index_routine(index, rtn, "AOI", aoi_name)

    return index


def search_xref(
    index: Dict[str, List[Dict[str, Any]]],
    pattern: str,
    max_results: int = 100,
) -> Dict[str, Any]:
    """
    Searches the cross-reference index using a case-insensitive regex
    (falling back to literal substring match if the regex is invalid).
    """
    try:
        regex = re.compile(pattern, re.IGNORECASE)
    except re.error:
        regex = re.compile(re.escape(pattern), re.IGNORECASE)

    matches: List[Dict[str, Any]] = []
    total_hits = 0

    for symbol, refs in sorted(index.items()):
        if regex.search(symbol):
            total_hits += len(refs)
            if len(matches) < max_results:
                matches.append({
                    "symbol": symbol,
                    "reference_count": len(refs),
                    "references": refs[:25],
                })

    return {
        "pattern": pattern,
        "matching_symbols": len(matches),
        "total_references": total_hits,
        "truncated": len(matches) >= max_results,
        "matches": matches,
    }
