"""Read-only online adapter for Rockwell Logix Designer."""

import asyncio
import logging
import os
from threading import Lock
from typing import Dict, List, Optional, Any

from .base import PLCAdapter, AdapterMode, UnsupportedOperationError, PLCAdapterError
from ..sdk_client import Studio5000SDKClient
from ..l5x_builder import L5XBuilder

logger = logging.getLogger("studio5000_live_mcp.adapters.online")


class LogixOnlineAdapter(PLCAdapter):
    """Reads routines and tags using the Rockwell Logix Designer SDK."""

    def __init__(self, acd_path: Optional[str] = None):
        self._lock = Lock()
        self._acd_path: Optional[str] = os.path.abspath(acd_path) if acd_path else None
        self._client: Optional[Studio5000SDKClient] = None
        if self._acd_path and os.path.isfile(self._acd_path):
            self._client = Studio5000SDKClient(self._acd_path)

    @property
    def adapter_mode(self) -> AdapterMode:
        return AdapterMode.ONLINE

    @property
    def active_project_path(self) -> Optional[str]:
        return self._acd_path

    @property
    def is_connected(self) -> bool:
        return self._client is not None and self._client.is_online

    def set_project(self, acd_path: str) -> None:
        """Sets or switches the active .ACD project file."""
        abs_path = os.path.abspath(acd_path)
        if not os.path.isfile(abs_path):
            raise PLCAdapterError(
                f"ACD project file does not exist: {abs_path}",
                remediation="Provide a valid absolute path to an existing Studio 5000 .ACD project."
            )
        with self._lock:
            if self._client and self._acd_path == abs_path:
                return
            if self._client:
                self._client.close()
            self._acd_path = abs_path
            self._client = Studio5000SDKClient(abs_path)
        logger.info(f"LogixOnlineAdapter configured with ACD: {self._acd_path}")

    def _ensure_client(self) -> Studio5000SDKClient:
        if not self._client:
            if not self._acd_path:
                raise PLCAdapterError(
                    "No .ACD project configured for online adapter. Set STUDIO5000_ACD_PATH or call set_active_project.",
                    remediation="Call set_active_project with the path to your .ACD file."
                )
            self._client = Studio5000SDKClient(self._acd_path)
        return self._client

    def clear_project(self) -> None:
        with self._lock:
            if self._client:
                self._client.close()
            self._client = None
            self._acd_path = None

    # ==========================================
    # READ OPERATIONS
    # ==========================================

    def read_routine(self, program_name: str, routine_name: str) -> Dict[str, Any]:
        """Fetches live ladder logic from controller with pending edit states."""
        try:
            with self._lock:
                return asyncio.run(self._ensure_client().read_routine(program_name, routine_name))
        except PLCAdapterError:
            raise
        except Exception as e:
            logger.error(f"Failed to read online routine '{program_name}/{routine_name}': {e}", exc_info=True)
            raise PLCAdapterError(
                f"Failed to read online routine '{program_name}/{routine_name}': {e}",
                remediation="Ensure Studio 5000 is open with the controller online and routine name is spelled correctly."
            )

    def read_tag(self, tag_name: str, program_name: Optional[str] = None) -> Dict[str, Any]:
        """Fetches live tag value, data type, and access properties from controller."""
        try:
            with self._lock:
                return asyncio.run(self._ensure_client().read_tag(tag_name, program_name))
        except PLCAdapterError:
            raise
        except Exception as e:
            logger.error(f"Failed to read online tag '{tag_name}': {e}", exc_info=True)
            raise PLCAdapterError(
                f"Failed to read online tag '{tag_name}': {e}",
                remediation="Verify tag exists in controller or program scope and controller is in online or run mode."
            )

    # ==========================================
    # ONLINE EDIT LIFECYCLE
    # ==========================================

    def propose_edit(
        self,
        program_name: str,
        routine_name: str,
        insert_position: int,
        replace_count: int,
        new_rungs: List[str],
        new_rung_comments: Optional[List[str]] = None,
        new_tags: Optional[List[Dict[str, Any]]] = None
    ) -> Dict[str, Any]:
        self._reject_online_edit("propose_edit")

    def test_edits(self, program_name: str, routine_name: str) -> Dict[str, Any]:
        self._reject_online_edit("test_edits")

    def untest_edits(self, program_name: str, routine_name: str) -> Dict[str, Any]:
        self._reject_online_edit("untest_edits")

    def assemble_edits(self, program_name: str, routine_name: str, confirmed: bool = False) -> Dict[str, Any]:
        self._reject_online_edit("assemble_edits")

    @staticmethod
    def _reject_online_edit(tool_name: str) -> None:
        raise UnsupportedOperationError(
            f"{tool_name} is unavailable. This adapter cannot verify the edit target and safeguards.",
            remediation="Review and manage online edits in Studio 5000 Logix Designer."
        )

    # ==========================================
    # OFFLINE / CODE GEN UTILITIES
    # ==========================================

    def parse_l5x(self, file_path: Optional[str] = None) -> Dict[str, Any]:
        """Delegates L5X parsing to offline utility."""
        from .logix_offline import LogixOfflineAdapter
        return LogixOfflineAdapter().parse_l5x(file_path)

    def translate_to_neutral_text(self, xml_content_or_file: str) -> Dict[str, Any]:
        """Delegates NeutralText translation to offline utility."""
        from .logix_offline import LogixOfflineAdapter
        return LogixOfflineAdapter().translate_to_neutral_text(xml_content_or_file)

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
        """Delegates L5X generation to offline utility."""
        from .logix_offline import LogixOfflineAdapter
        return LogixOfflineAdapter().generate_l5x_import(
            target_type=target_type,
            target_name=target_name,
            rungs=rungs,
            program_name=program_name,
            controller_name=controller_name,
            description=description,
            rung_comments=rung_comments,
            parameters=parameters,
            local_tags=local_tags,
            software_revision=software_revision,
            output_path=output_path
        )
