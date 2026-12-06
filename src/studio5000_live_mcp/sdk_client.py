"""Read-only Rockwell Logix Designer SDK client."""

import inspect
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Optional

try:
    import logix_designer_sdk as sdk
    from logix_designer_sdk.enums import ConnectedState, DataType, OperationMode

    SDK_AVAILABLE = True
except ImportError:
    SDK_AVAILABLE = False
    sdk = None


async def _sdk_call(method, *args):
    """Support both synchronous and asynchronous SDK releases."""
    result = method(*args)
    return await result if inspect.isawaitable(result) else result


class Studio5000SDKClient:
    def __init__(self, acd_path: str):
        self.acd_path = acd_path
        self.project: Optional[Any] = None
        self.is_online = False

    def close(self) -> None:
        project = self.project
        self.project = None
        self.is_online = False
        if project is not None:
            project.close()

    async def connect(self) -> None:
        if not SDK_AVAILABLE:
            raise RuntimeError("Rockwell Logix Designer SDK (logix_designer_sdk) is not installed.")
        if not Path(self.acd_path).is_file():
            raise FileNotFoundError(f"Project file not found: {self.acd_path}")

        if self.project is None:
            self.project = await _sdk_call(sdk.LogixProject.open_logix_project, self.acd_path)
        try:
            state = await _sdk_call(self.project.read_connected_state)
            if state != ConnectedState.ONLINE:
                await _sdk_call(self.project.go_online)
                state = await _sdk_call(self.project.read_connected_state)
            if state != ConnectedState.ONLINE:
                raise RuntimeError(f"Controller is still in state {state.name}.")
            self.is_online = True
        except Exception:
            self.close()
            raise

    async def _export(self, xpath: str) -> ET.Element:
        with tempfile.TemporaryDirectory(prefix="studio5000-export-") as tmp_dir:
            path = Path(tmp_dir, "export.L5X")
            await _sdk_call(self.project.partial_export_to_xml_file, xpath, str(path))
            return ET.parse(path).getroot()

    async def read_routine(self, program_name: str, routine_name: str) -> dict[str, Any]:
        await self.connect()
        xpath = f"Controller/Programs/Program[@Name='{program_name}']/Routines/Routine[@Name='{routine_name}']"
        root = await self._export(xpath)
        routine = root.find(f"./{xpath}")
        if routine is None:
            raise ValueError(f"Routine '{routine_name}' not found in program '{program_name}'.")

        rungs = [
            {
                "number": int(rung.get("Number", 0)),
                "type": rung.get("Type", "N"),
                "comment": (rung.findtext("Comment") or "").strip(),
                "logic": (rung.findtext("Text") or "").strip(),
            }
            for rung in routine.findall("./RLLContent/Rung")
        ]
        return {
            "program": program_name,
            "routine": routine_name,
            "type": routine.get("Type", "RLL"),
            "rung_count": len(rungs),
            "has_pending_edits": any(rung["type"] != "N" for rung in rungs),
            "rungs": rungs,
        }

    async def read_tag(self, tag_name: str, program_name: Optional[str] = None) -> dict[str, Any]:
        await self.connect()
        scope_path = f"Controller/Programs/Program[@Name='{program_name}']" if program_name else "Controller"
        xpath = f"{scope_path}/Tags/Tag[@Name='{tag_name}']"
        root = await self._export(xpath)
        tag = root.find(f"./{xpath}")
        if tag is None:
            raise ValueError(f"Tag '{tag_name}' not found in scope '{program_name or 'Controller'}'.")

        data_type = tag.get("DataType", "UNKNOWN")
        scalar_type = {"STRING_16": "string", "STRING_32": "string"}.get(data_type, data_type.lower())
        typed_reader = getattr(self.project, f"get_tag_value_{scalar_type}", None)
        if typed_reader is not None and not tag.get("Dimensions"):
            value = await _sdk_call(typed_reader, xpath, OperationMode.ONLINE)
            if isinstance(value, bytes):
                value = int.from_bytes(value, byteorder="little")
        else:
            raw = await _sdk_call(self.project.get_tag_value, xpath, OperationMode.ONLINE, DataType.BYTE_ARRAY)
            value = f"<bytes len={len(raw)}>"

        return {
            "tag": tag_name,
            "scope": program_name or "Controller",
            "data_type": data_type,
            "value": value,
            "external_access": tag.get("ExternalAccess", "Read/Write"),
            "tag_type": tag.get("TagType", "Base"),
            "usage": tag.get("Usage", "Local"),
            "is_alias": bool(tag.get("AliasFor")),
        }
