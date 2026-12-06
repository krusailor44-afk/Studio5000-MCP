"""
Logix Offline Adapter for Studio 5000 MCP Server.

Provides offline code generation, XML parsing, and NeutralText translation:
1. parse_l5x: Ingests Rockwell .L5X XML exports and extracts controller metadata,
   UDTs, tags, programs, routines, and hardware modules.
2. translate_to_neutral_text: Converts verbose XML ladder rungs into compact
   Logix NeutralText syntax to optimize LLM context usage.
3. generate_l5x_import: Packages AI-generated NeutralText into strictly formatted,
   schema-compliant .L5X files for error-free Studio 5000 import.
4. Offline tag and routine queries directly against loaded .L5X files.
"""

import os
import re
import logging
from typing import Dict, List, Optional, Any, Tuple
import xml.etree.ElementTree as ET

from .base import PLCAdapter, AdapterMode, UnsupportedOperationError, PLCAdapterError
from ..l5x_builder import L5XBuilder, L5XValidationError
from ..safety_validator import SafetyValidator
from ..xref import build_xref, search_xref

logger = logging.getLogger("studio5000_live_mcp.adapters.offline")


class LogixOfflineAdapter(PLCAdapter):
    """
    Adapter implementing offline code generation, .L5X parsing, and NeutralText
    translation without requiring a physical controller connection or Logix SDK.
    """

    def __init__(self, l5x_path: Optional[str] = None):
        self._l5x_path: Optional[str] = os.path.abspath(l5x_path) if l5x_path else None
        self._cached_tree: Optional[ET.ElementTree] = None
        self._cached_root: Optional[ET.Element] = None
        self._cached_mtime_ns: Optional[int] = None
        self._xref_cache: Dict[Tuple[str, int], Dict[str, List[Dict[str, Any]]]] = {}
        self._external_root_cache: Dict[Tuple[str, int], ET.Element] = {}
        if self._l5x_path and os.path.exists(self._l5x_path):
            self._load_tree(self._l5x_path)

    @property
    def adapter_mode(self) -> AdapterMode:
        return AdapterMode.OFFLINE

    @property
    def active_project_path(self) -> Optional[str]:
        return self._l5x_path

    @property
    def is_connected(self) -> bool:
        return self._cached_root is not None

    def set_project(self, l5x_path: str) -> None:
        """Loads and caches an offline .L5X project file."""
        abs_path = os.path.abspath(l5x_path)
        if not os.path.exists(abs_path):
            raise PLCAdapterError(
                f"L5X file does not exist: {abs_path}",
                remediation="Verify the file path exists and is an exported Rockwell .L5X document."
            )
        self._load_tree(abs_path)
        self._l5x_path = abs_path
        logger.info(f"LogixOfflineAdapter loaded L5X: {self._l5x_path}")

    def _load_tree(self, path: str) -> None:
        try:
            self._cached_tree = ET.parse(path)
            self._cached_root = self._cached_tree.getroot()
            self._cached_mtime_ns = os.stat(path).st_mtime_ns
        except ET.ParseError as e:
            raise PLCAdapterError(
                f"Invalid XML syntax in L5X file '{path}': {e}",
                remediation="Ensure file is an uncorrupted UTF-8 Rockwell Logix XML document."
            )

    @staticmethod
    def _get_description(elem: ET.Element) -> str:
        """Extracts description from either Description attribute or <Description> child element."""
        attr_desc = elem.attrib.get("Description")
        if attr_desc:
            return attr_desc.strip()
        desc_elem = elem.find("Description")
        if desc_elem is not None and desc_elem.text:
            return desc_elem.text.strip()
        return ""

    def _resolve_root(self, file_path: Optional[str] = None) -> Tuple[ET.Element, str, int]:
        """Resolves an L5X root Element with mtime-aware caching."""
        target = file_path or self._l5x_path
        if not target:
            raise PLCAdapterError(
                "No L5X file path specified and no active L5X project is loaded.",
                remediation="Pass a valid file_path or call set_active_project first."
            )
        abs_path = os.path.abspath(target)
        if not os.path.exists(abs_path):
            raise PLCAdapterError(f"File not found: {abs_path}")

        mtime_ns = os.stat(abs_path).st_mtime_ns
        if self._l5x_path == abs_path and self._cached_root is not None and self._cached_mtime_ns == mtime_ns:
            return self._cached_root, abs_path, mtime_ns

        cache_key = (abs_path, mtime_ns)
        if cache_key in self._external_root_cache:
            return self._external_root_cache[cache_key], abs_path, mtime_ns

        try:
            root = ET.parse(abs_path).getroot()
        except ET.ParseError as e:
            raise PLCAdapterError(f"Invalid XML syntax in L5X file '{abs_path}': {e}")

        if len(self._external_root_cache) >= 16:
            self._external_root_cache.clear()
        self._external_root_cache[cache_key] = root
        return root, abs_path, mtime_ns

    @staticmethod
    def _extract_routine_body(routine_elem: ET.Element) -> Dict[str, Any]:
        """Extracts RLL rungs or Structured Text (ST) lines from a <Routine> element."""
        r_type = routine_elem.attrib.get("Type", "RLL").upper()
        if r_type == "RLL":
            rll_content = routine_elem.find("RLLContent")
            rungs_data = []
            if rll_content is not None:
                for rung in rll_content.findall("Rung"):
                    num = int(rung.attrib.get("Number", 0))
                    rung_t = rung.attrib.get("Type", "N")
                    comment = LogixOfflineAdapter._get_description(rung)
                    if not comment:
                        c_elem = rung.find("Comment")
                        comment = c_elem.text.strip() if c_elem is not None and c_elem.text else ""
                    text_elem = rung.find("Text")
                    logic = text_elem.text.strip() if text_elem is not None and text_elem.text else ""
                    rungs_data.append({
                        "number": num,
                        "type": rung_t,
                        "comment": comment,
                        "logic": logic,
                    })
            return {"type": "RLL", "rung_count": len(rungs_data), "rungs": rungs_data}
        elif r_type == "ST":
            st_content = routine_elem.find("STContent")
            lines = []
            if st_content is not None:
                for line_elem in st_content.findall("Line"):
                    lines.append(line_elem.text or "")
            code = "\n".join(lines)
            return {"type": "ST", "line_count": len(lines), "code": code}
        else:
            return {"type": r_type, "note": f"{r_type} detailed parsing is not yet supported."}

    # ==========================================
    # OFFLINE PARSING & INSPECTION
    # ==========================================

    def parse_l5x(self, file_path: Optional[str] = None) -> Dict[str, Any]:
        """
        Parses an .L5X XML file and extracts controller configuration, UDTs, tags,
        programs, routines, and I/O modules into structured JSON.
        """
        target_path = file_path or self._l5x_path
        if not target_path:
            raise PLCAdapterError(
                "No L5X file path specified and no active L5X project is loaded.",
                remediation="Call parse_l5x with a valid file_path or call set_active_project first."
            )

        abs_path = os.path.abspath(target_path)
        if not os.path.exists(abs_path):
            raise PLCAdapterError(f"File not found: {abs_path}")

        try:
            tree = ET.parse(abs_path)
            root = tree.getroot()
        except Exception as e:
            raise PLCAdapterError(f"Failed to parse L5X XML: {e}")

        # 1. Controller Metadata
        target_name = root.attrib.get("TargetName", "")
        target_type = root.attrib.get("TargetType", "")
        software_revision = root.attrib.get("SoftwareRevision", "")
        schema_revision = root.attrib.get("SchemaRevision", "")

        controller_elem = root.find(".//Controller")
        controller_name = controller_elem.attrib.get("Name", target_name) if controller_elem is not None else target_name
        processor_type = controller_elem.attrib.get("ProcessorType", "") if controller_elem is not None else ""

        # 2. Data Types (UDTs)
        udts = []
        for dt_elem in root.findall(".//DataType"):
            dt_name = dt_elem.attrib.get("Name", "")
            desc_elem = dt_elem.find("Description")
            desc = desc_elem.text.strip() if desc_elem is not None and desc_elem.text else ""
            members = []
            for mem in dt_elem.findall(".//Member"):
                members.append({
                    "name": mem.attrib.get("Name", ""),
                    "data_type": mem.attrib.get("DataType", ""),
                    "dimension": mem.attrib.get("Dimension", "0"),
                    "radix": mem.attrib.get("Radix", "Decimal")
                })
            udts.append({
                "name": dt_name,
                "description": desc,
                "member_count": len(members),
                "members": members
            })

        # 3. Controller-Scoped Tags
        controller_tags = []
        for tag in root.findall("./Controller/Tags/Tag") or root.findall(".//Tags[@Use='Context']/Tag"):
            name = tag.attrib.get("Name", "")
            desc_elem = tag.find("Description")
            desc = desc_elem.text.strip() if desc_elem is not None and desc_elem.text else ""
            controller_tags.append({
                "name": name,
                "data_type": tag.attrib.get("DataType", ""),
                "tag_type": tag.attrib.get("TagType", "Base"),
                "dimensions": tag.attrib.get("Dimensions", "0"),
                "constant": tag.attrib.get("Constant", "false"),
                "external_access": tag.attrib.get("ExternalAccess", "Read/Write"),
                "description": desc
            })

        # 4. Programs & Routines
        programs = []
        for prog in root.findall(".//Program"):
            p_name = prog.attrib.get("Name", "")
            p_type = prog.attrib.get("Type", "Normal")
            main_routine = prog.attrib.get("MainRoutineName", "")
            fault_routine = prog.attrib.get("FaultRoutineName", "")

            routines = []
            for rtn in prog.findall(".//Routine"):
                r_name = rtn.attrib.get("Name", "")
                r_type = rtn.attrib.get("Type", "RLL")
                rll_content = rtn.find("RLLContent")
                rung_count = len(rll_content.findall("Rung")) if rll_content is not None else 0
                routines.append({
                    "name": r_name,
                    "type": r_type,
                    "rung_count": rung_count
                })

            p_tags = len(prog.findall(".//Tag"))
            programs.append({
                "name": p_name,
                "type": p_type,
                "main_routine": main_routine,
                "fault_routine": fault_routine,
                "routine_count": len(routines),
                "routines": routines,
                "program_tag_count": p_tags
            })

        # 5. Add-On Instruction Definitions (AOIs)
        aois = []
        for aoi in root.findall(".//AddOnInstructionDefinition"):
            aoi_name = aoi.attrib.get("Name", "")
            revision = aoi.attrib.get("Revision", "")
            desc_elem = aoi.find("Description")
            desc = desc_elem.text.strip() if desc_elem is not None and desc_elem.text else ""
            param_count = len(aoi.findall(".//Parameter"))
            aois.append({
                "name": aoi_name,
                "revision": revision,
                "description": desc,
                "parameter_count": param_count
            })

        # 6. Hardware Modules
        modules = []
        for mod in root.findall(".//Module"):
            modules.append({
                "name": mod.attrib.get("Name", ""),
                "catalog_number": mod.attrib.get("CatalogNumber", ""),
                "slot": mod.attrib.get("Slot", ""),
                "parent_module": mod.attrib.get("ParentModule", "")
            })

        return {
            "status": "success",
            "file_path": abs_path,
            "target_type": target_type,
            "target_name": target_name,
            "controller_name": controller_name,
            "processor_type": processor_type,
            "software_revision": software_revision,
            "udt_count": len(udts),
            "udts": udts,
            "controller_tag_count": len(controller_tags),
            "controller_tags": controller_tags[:50],  # Return top 50 in summary
            "program_count": len(programs),
            "programs": programs,
            "aoi_count": len(aois),
            "aois": aois,
            "module_count": len(modules),
            "modules": modules
        }

    # ==========================================
    # NEUTRALTEXT TRANSLATION (Token Optimization)
    # ==========================================

    def translate_to_neutral_text(self, xml_content_or_file: str) -> Dict[str, Any]:
        """
        Converts verbose XML ladder rungs into compact Logix NeutralText.
        Strips verbose XML wrappers to save up to 90% LLM context window tokens.
        """
        raw_xml = xml_content_or_file.strip()
        if os.path.exists(raw_xml):
            with open(raw_xml, "r", encoding="utf-8") as f:
                raw_xml = f.read()

        try:
            root = ET.fromstring(raw_xml)
        except Exception:
            # Wrap snippet if not root
            try:
                root = ET.fromstring(f"<Root>{raw_xml}</Root>")
            except Exception as e:
                raise PLCAdapterError(f"Failed to parse XML content for NeutralText translation: {e}")

        rungs_output = []
        raw_rungs = root.findall(".//Rung")
        if not raw_rungs and root.tag == "Rung":
            raw_rungs = [root]

        for rung in raw_rungs:
            num = rung.attrib.get("Number", "?")
            rung_type = rung.attrib.get("Type", "N")
            comment_elem = rung.find("Comment")
            comment = comment_elem.text.strip() if comment_elem is not None and comment_elem.text else ""
            text_elem = rung.find("Text")
            logic = text_elem.text.strip() if text_elem is not None and text_elem.text else ""

            # Format compact NeutralText line
            lines = []
            if comment:
                lines.append(f"// Rung {num}: {comment}")
            type_indicator = f"[{rung_type}] " if rung_type != "N" else ""
            lines.append(f"Rung {num}: {type_indicator}{logic}")
            rungs_output.append("\n".join(lines))

        compact_neutral_text = "\n\n".join(rungs_output)
        xml_len = len(raw_xml)
        text_len = len(compact_neutral_text)
        reduction_pct = round(((xml_len - text_len) / xml_len) * 100, 1) if xml_len > 0 else 0.0

        return {
            "status": "success",
            "rung_count": len(raw_rungs),
            "neutral_text": compact_neutral_text,
            "metrics": {
                "xml_characters": xml_len,
                "neutral_text_characters": text_len,
                "token_reduction_percent": reduction_pct
            }
        }

    # ==========================================
    # CODE GENERATION & L5X PACKAGING
    # ==========================================

    def generate_l5x_import(
        self,
        target_type: str,
        target_name: str,
        rungs: List[str],
        program_name: Optional[str] = None,
        controller_name: str = "Controller",
        description: str = "",
        rung_comments: Optional[List[str]] = None,
        parameters: Optional[List[Dict[str, Any]]] = None,
        local_tags: Optional[List[Dict[str, Any]]] = None,
        software_revision: str = L5XBuilder.DEFAULT_SOFTWARE_REVISION,
        output_path: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Packages AI-generated NeutralText ladder logic into a strictly formatted,
        schema-compliant Rockwell .L5X file for error-free Studio 5000 import.
        """
        norm_type = target_type.strip().lower()
        if "aoi" in norm_type or "addon" in norm_type or norm_type == "addoninstructiondefinition":
            # Build AOI definition envelope
            xml_content = L5XBuilder.build_aoi_envelope(
                controller_name=controller_name,
                aoi_name=target_name,
                description=description,
                parameters=parameters,
                local_tags=local_tags,
                rungs=rungs,
                rung_comments=rung_comments,
                software_revision=software_revision
            )
            ret_target_type = "AddOnInstructionDefinition"
        else:
            # Build Routine partial import envelope
            prog = program_name or "MainProgram"
            xml_content = L5XBuilder.build_partial_import_envelope(
                controller_name=controller_name,
                program_name=prog,
                routine_name=target_name,
                rungs=rungs,
                rung_comments=rung_comments,
                software_revision=software_revision
            )
            ret_target_type = "Routine"

        result = {
            "status": "success",
            "target_type": ret_target_type,
            "target_name": target_name,
            "rung_count": len(rungs),
            "xml_characters": len(xml_content)
        }

        if output_path:
            save_res = L5XBuilder.save_l5x_file(output_path, xml_content)
            result["file_path"] = save_res["file_path"]
            result["bytes_written"] = save_res["bytes_written"]
        else:
            result["xml_content"] = xml_content

        return result

    # ==========================================
    # OFFLINE READ OPERATIONS
    # ==========================================

    def read_routine(self, program_name: str, routine_name: str) -> Dict[str, Any]:
        """Extracts routine logic (RLL rungs or Structured Text ST lines) from the loaded offline .L5X file."""
        if self._cached_root is None:
            raise PLCAdapterError("No offline .L5X project loaded. Call set_active_project first.")

        xpath = f".//Program[@Name='{program_name}']//Routine[@Name='{routine_name}']"
        routine_elem = self._cached_root.find(xpath)
        if routine_elem is None:
            routine_elem = self._cached_root.find(f".//Routine[@Name='{routine_name}']")

        if routine_elem is None:
            raise PLCAdapterError(
                f"Routine '{routine_name}' not found in loaded L5X (program='{program_name}').",
                remediation="Use parse_l5x to inspect available programs and routines in the file."
            )

        body = self._extract_routine_body(routine_elem)
        return {
            "source": "offline_l5x",
            "file": self._l5x_path,
            "program": program_name,
            "routine": routine_name,
            **body,
        }

    def list_tags(
        self,
        scope: str = "",
        data_type: str = "",
        file_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Lists tags in the L5X file, optionally filtered by scope ('controller' or program name) and/or data_type."""
        root, abs_path, _ = self._resolve_root(file_path)
        tags_out: List[Dict[str, Any]] = []
        norm_scope = scope.strip().lower()
        norm_dtype = data_type.strip().lower()

        def _collect(tag_elem: ET.Element, tag_scope: str) -> None:
            dtype = tag_elem.attrib.get("DataType", "")
            if norm_dtype and dtype.lower() != norm_dtype:
                return
            entry: Dict[str, Any] = {
                "name": tag_elem.attrib.get("Name", ""),
                "scope": tag_scope,
                "data_type": dtype,
                "tag_type": tag_elem.attrib.get("TagType", "Base"),
                "external_access": tag_elem.attrib.get("ExternalAccess", "Read/Write"),
            }
            dims = tag_elem.attrib.get("Dimensions")
            if dims and dims != "0":
                entry["dimensions"] = dims
            alias_for = tag_elem.attrib.get("AliasFor")
            if alias_for:
                entry["alias_for"] = alias_for
            desc = self._get_description(tag_elem)
            if desc:
                entry["description"] = desc
            tags_out.append(entry)

        if not norm_scope or norm_scope == "controller":
            for t in root.findall("./Controller/Tags/Tag"):
                _collect(t, "Controller")

        if norm_scope != "controller":
            for prog in root.findall(".//Program"):
                p_name = prog.attrib.get("Name", "")
                if norm_scope and p_name.lower() != norm_scope:
                    continue
                for t in prog.findall("./Tags/Tag"):
                    _collect(t, p_name)

        return {
            "status": "success",
            "file_path": abs_path,
            "scope_filter": scope or "all",
            "data_type_filter": data_type or "all",
            "tag_count": len(tags_out),
            "tags": tags_out,
        }

    def get_udt(self, udt_name: str = "", file_path: Optional[str] = None) -> Dict[str, Any]:
        """Lists UDT names or retrieves full member definitions (skipping Hidden='true' internal members)."""
        root, abs_path, _ = self._resolve_root(file_path)
        norm_name = udt_name.strip().lower()

        udts_found: List[Dict[str, Any]] = []
        for dt in root.findall(".//DataTypes/DataType"):
            if dt.attrib.get("Family", "NoFamily") != "NoFamily":
                continue
            name = dt.attrib.get("Name", "")
            if norm_name and name.lower() != norm_name:
                continue

            members: List[Dict[str, Any]] = []
            for mem in dt.findall("./Members/Member"):
                if mem.attrib.get("Hidden", "false").lower() == "true":
                    continue
                m_info: Dict[str, Any] = {
                    "name": mem.attrib.get("Name", ""),
                    "data_type": mem.attrib.get("DataType", ""),
                    "radix": mem.attrib.get("Radix", "Decimal"),
                }
                dim = mem.attrib.get("Dimension")
                if dim and dim != "0":
                    m_info["dimension"] = dim
                target = mem.attrib.get("Target")
                if target:
                    m_info["target"] = target
                    m_info["bit_number"] = mem.attrib.get("BitNumber", "")
                m_desc = self._get_description(mem)
                if m_desc:
                    m_info["description"] = m_desc
                members.append(m_info)

            udt_entry: Dict[str, Any] = {
                "name": name,
                "description": self._get_description(dt),
                "member_count": len(members),
                "members": members,
            }
            udts_found.append(udt_entry)

        if norm_name and not udts_found:
            raise PLCAdapterError(
                f"UDT '{udt_name}' not found in '{abs_path}'.",
                remediation="Call get_udt without udt_name to list all available User-Defined Types."
            )

        return {
            "status": "success",
            "file_path": abs_path,
            "udt_count": len(udts_found),
            "udts": udts_found,
        }

    def get_aoi(self, aoi_name: str = "", file_path: Optional[str] = None) -> Dict[str, Any]:
        """Lists AOIs or retrieves full definition (parameters, local tags, and RLL/ST routines)."""
        root, abs_path, _ = self._resolve_root(file_path)
        norm_name = aoi_name.strip().lower()

        aois_found: List[Dict[str, Any]] = []
        for aoi in root.findall(".//AddOnInstructionDefinitions/AddOnInstructionDefinition"):
            name = aoi.attrib.get("Name", "")
            if norm_name and name.lower() != norm_name:
                continue

            if not norm_name:
                aois_found.append({
                    "name": name,
                    "revision": aoi.attrib.get("Revision", ""),
                    "vendor": aoi.attrib.get("Vendor", ""),
                    "description": self._get_description(aoi),
                })
                continue

            params = [
                {
                    "name": p.attrib.get("Name", ""),
                    "data_type": p.attrib.get("DataType", ""),
                    "usage": p.attrib.get("Usage", ""),
                    "required": p.attrib.get("Required", "false").lower() == "true",
                    "visible": p.attrib.get("Visible", "true").lower() == "true",
                    "external_access": p.attrib.get("ExternalAccess", "Read/Write"),
                    "description": self._get_description(p),
                }
                for p in aoi.findall("./Parameters/Parameter")
            ]
            local_tags = [
                {
                    "name": lt.attrib.get("Name", ""),
                    "data_type": lt.attrib.get("DataType", ""),
                    "external_access": lt.attrib.get("ExternalAccess", "None"),
                    "description": self._get_description(lt),
                }
                for lt in aoi.findall("./LocalTags/LocalTag")
            ]
            routines = []
            for rtn in aoi.findall("./Routines/Routine"):
                routines.append({
                    "name": rtn.attrib.get("Name", ""),
                    **self._extract_routine_body(rtn),
                })

            aois_found.append({
                "name": name,
                "revision": aoi.attrib.get("Revision", ""),
                "vendor": aoi.attrib.get("Vendor", ""),
                "description": self._get_description(aoi),
                "parameter_count": len(params),
                "parameters": params,
                "local_tag_count": len(local_tags),
                "local_tags": local_tags,
                "routines": routines,
            })

        if norm_name and not aois_found:
            raise PLCAdapterError(
                f"AOI '{aoi_name}' not found in '{abs_path}'.",
                remediation="Call get_aoi without aoi_name to list available Add-On Instructions."
            )

        return {
            "status": "success",
            "file_path": abs_path,
            "aoi_count": len(aois_found),
            "aois": aois_found,
        }

    def list_modules(self, file_path: Optional[str] = None) -> Dict[str, Any]:
        """Lists I/O hardware modules with catalog number, parent, slot address, and inhibited status."""
        root, abs_path, _ = self._resolve_root(file_path)
        modules_out: List[Dict[str, Any]] = []

        for mod in root.findall(".//Modules/Module"):
            slot = mod.attrib.get("Slot", "")
            if not slot:
                port = mod.find("./Ports/Port")
                if port is not None:
                    slot = port.attrib.get("Address", "")

            entry: Dict[str, Any] = {
                "name": mod.attrib.get("Name", ""),
                "catalog_number": mod.attrib.get("CatalogNumber", ""),
                "parent_module": mod.attrib.get("ParentModule", ""),
                "slot": slot,
                "inhibited": mod.attrib.get("Inhibited", "false").lower() == "true",
            }
            desc = self._get_description(mod)
            if desc:
                entry["description"] = desc
            modules_out.append(entry)

        return {
            "status": "success",
            "file_path": abs_path,
            "module_count": len(modules_out),
            "modules": modules_out,
        }

    def search_logic(
        self,
        pattern: str,
        file_path: Optional[str] = None,
        max_results: int = 100,
    ) -> Dict[str, Any]:
        """Searches the cached cross-reference index for symbols matching `pattern` across all RLL/ST routines."""
        root, abs_path, mtime_ns = self._resolve_root(file_path)
        cache_key = (abs_path, mtime_ns)

        if cache_key not in self._xref_cache:
            if len(self._xref_cache) >= 16:
                self._xref_cache.clear()
            self._xref_cache[cache_key] = build_xref(root)

        res = search_xref(self._xref_cache[cache_key], pattern=pattern, max_results=max_results)
        res["status"] = "success"
        res["file_path"] = abs_path
        return res

    def read_tag(self, tag_name: str, program_name: Optional[str] = None) -> Dict[str, Any]:
        """Extracts tag definition and initial data from the loaded offline .L5X file."""
        if self._cached_root is None:
            raise PLCAdapterError("No offline .L5X project loaded. Call set_active_project first.")

        if program_name:
            tag_elem = self._cached_root.find(f".//Program[@Name='{program_name}']//Tag[@Name='{tag_name}']")
            scope = program_name
        else:
            tag_elem = self._cached_root.find(f".//Controller/Tags/Tag[@Name='{tag_name}']")
            scope = "Controller"

        if tag_elem is None:
            tag_elem = self._cached_root.find(f".//Tag[@Name='{tag_name}']")
            scope = "Global"

        if tag_elem is None:
            raise PLCAdapterError(
                f"Tag '{tag_name}' not found in loaded L5X file.",
                remediation="Use parse_l5x to inspect declared tags."
            )

        desc_elem = tag_elem.find("Description")
        desc = desc_elem.text.strip() if desc_elem is not None and desc_elem.text else ""

        # Default data extraction
        val_elem = tag_elem.find(".//DataValue")
        initial_val = val_elem.attrib.get("Value") if val_elem is not None else None

        return {
            "source": "offline_l5x",
            "tag": tag_name,
            "scope": scope,
            "data_type": tag_elem.attrib.get("DataType", "UNKNOWN"),
            "initial_value": initial_val,
            "external_access": tag_elem.attrib.get("ExternalAccess", "Read/Write"),
            "tag_type": tag_elem.attrib.get("TagType", "Base"),
            "is_alias": bool(tag_elem.attrib.get("AliasFor")),
            "description": desc
        }

    # ==========================================
    # UNSUPPORTED ONLINE OPERATIONS
    # ==========================================

    def propose_edit(self, *args, **kwargs) -> Dict[str, Any]:
        raise UnsupportedOperationError(
            "propose_edit is an online controller operation and is unavailable in offline .L5X mode. "
            "To push live edits to a controller, load a live .ACD project via set_active_project or the SDK. "
            "To generate offline logic, call generate_l5x_import instead."
        )

    def test_edits(self, program_name: str, routine_name: str) -> Dict[str, Any]:
        raise UnsupportedOperationError(
            "test_edits requires an active online controller connection (Studio 5000 in REM Run/Prog mode). "
            "This operation is not supported when working with offline .L5X files."
        )

    def untest_edits(self, program_name: str, routine_name: str) -> Dict[str, Any]:
        raise UnsupportedOperationError(
            "untest_edits requires an active online controller connection. "
            "This operation is not supported when working with offline .L5X files."
        )

    def assemble_edits(self, program_name: str, routine_name: str, confirmed: bool = False) -> Dict[str, Any]:
        raise UnsupportedOperationError(
            "assemble_edits permanently commits pending edits on a running controller via SDK. "
            "This operation is not supported when working with offline .L5X files."
        )
