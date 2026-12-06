"""Read-only detection of a running Studio 5000 Logix Designer window."""

import ntpath
import sys
from typing import Optional


class Win32LifecycleDriver:
    @staticmethod
    def is_windows() -> bool:
        return sys.platform == "win32"

    @classmethod
    def find_studio5000_window(cls) -> Optional[int]:
        """Return a visible Logix Designer window only if the match is unambiguous."""
        if not cls.is_windows():
            return None

        import pywintypes
        import win32api
        import win32con
        import win32gui
        import win32process

        windows = []

        def inspect_window(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd):
                return
            try:
                title = win32gui.GetWindowText(hwnd)
                if not any(name in title for name in ("Logix Designer", "Studio 5000", "RSLogix 5000")):
                    return
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                permissions = win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ
                process = win32api.OpenProcess(permissions, False, pid)
                try:
                    executable = win32process.GetModuleFileNameEx(process, 0)
                finally:
                    process.Close()
            except pywintypes.error:
                return
            if ntpath.basename(executable).casefold() in {"logixdesigner.exe", "rslogix5000.exe"}:
                windows.append(hwnd)

        win32gui.EnumWindows(inspect_window, None)
        return windows[0] if len(windows) == 1 else None

    @classmethod
    def get_window_title(cls, hwnd: int) -> str:
        if not cls.is_windows() or not hwnd:
            return ""

        import win32gui

        return win32gui.GetWindowText(hwnd)
