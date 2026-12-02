"""
Lightweight Local Studio 5000 Help & Instruction Lookup.

Parses Rockwell Studio 5000's installed Oxygen WebHelp index
(`oxygen-webhelp/app/search/index/htmlFileInfoList.js`) using Python stdlib only
(zero heavy ML/vector-DB dependencies) and extracts clean topic text on demand.
"""

import os
import re
import json
from html.parser import HTMLParser
from typing import Dict, List, Optional, Any


DEFAULT_STUDIO5000_ENU = r"C:\Program Files (x86)\Rockwell Software\Studio 5000\Logix Designer\ENU"


class _HTMLTextExtractor(HTMLParser):
    """Extracts readable plain text from Studio 5000 Help HTML pages."""

    def __init__(self):
        super().__init__()
        self._skip_depth = 0
        self._chunks: List[str] = []

    def handle_starttag(self, tag: str, attrs):
        if tag in ("script", "style", "nav", "header", "footer"):
            self._skip_depth += 1
        elif tag in ("p", "div", "li", "tr", "h1", "h2", "h3", "h4", "br"):
            self._chunks.append("\n")

    def handle_endtag(self, tag: str):
        if tag in ("script", "style", "nav", "header", "footer") and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str):
        if self._skip_depth == 0:
            text = data.strip()
            if text:
                self._chunks.append(text + " ")

    def get_text(self) -> str:
        raw = "".join(self._chunks)
        lines = [re.sub(r"\s+", " ", line).strip() for line in raw.splitlines()]
        return "\n".join(line for line in lines if line)


class Studio5000HelpIndex:
    """Fast, zero-dependency index over installed Rockwell Studio 5000 HTML Help."""

    def __init__(self, doc_root: Optional[str] = None):
        self._doc_root = doc_root or os.environ.get("STUDIO5000_HELP_ROOT")
        self._entries: Optional[List[Dict[str, str]]] = None
        self._resolved_root: Optional[str] = None

    def discover_help_root(self) -> Optional[str]:
        """Finds the newest installed Studio 5000 rs5000 Help directory."""
        if self._doc_root and os.path.isdir(self._doc_root):
            return self._doc_root

        if not os.path.isdir(DEFAULT_STUDIO5000_ENU):
            return None

        candidates = []
        for entry in os.listdir(DEFAULT_STUDIO5000_ENU):
            help_dir = os.path.join(DEFAULT_STUDIO5000_ENU, entry, "Bin", "Help", "ENU", "rs5000")
            if os.path.isdir(help_dir):
                m = re.search(r"(\d+)", entry)
                ver = int(m.group(1)) if m else 0
                candidates.append((ver, help_dir))

        if not candidates:
            return None
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1]

    def _load_index(self) -> List[Dict[str, str]]:
        root = self.discover_help_root()
        if not root:
            raise FileNotFoundError(
                "Studio 5000 Help directory not found. Set STUDIO5000_HELP_ROOT or pass doc_root."
            )

        if self._entries is not None and self._resolved_root == root:
            return self._entries

        index_js = os.path.join(root, "oxygen-webhelp", "app", "search", "index", "htmlFileInfoList.js")
        entries: List[Dict[str, str]] = []

        if os.path.exists(index_js):
            with open(index_js, "r", encoding="utf-8", errors="ignore") as f:
                raw = f.read().strip()
            # Strip `var htmlFileInfoList = ` and trailing `;`
            start = raw.find("[")
            end = raw.rfind("]")
            if start != -1 and end != -1:
                items = json.loads(raw[start:end + 1])
                for item in items:
                    parts = item.split("@@@", 2)
                    if len(parts) >= 2:
                        rel_path = parts[0].strip()
                        title = parts[1].strip()
                        summary = parts[2].strip() if len(parts) > 2 else ""
                        # Derive category from folder path (e.g. help/clinset/bit/... -> bit)
                        segs = rel_path.split("/")
                        category = segs[2] if len(segs) >= 4 and segs[0] == "help" else segs[0]
                        entries.append({
                            "rel_path": rel_path,
                            "title": title,
                            "summary": summary,
                            "category": category,
                        })

        self._resolved_root = root
        self._entries = entries
        return entries

    def search(self, query: str, category: str = "", max_results: int = 15) -> Dict[str, Any]:
        """Searches Studio 5000 Help topics and instructions by keyword or mnemonic."""
        entries = self._load_index()
        q = query.strip().lower()
        cat_filter = category.strip().lower()

        if not q:
            return {
                "status": "success",
                "doc_root": self._resolved_root,
                "total_indexed": len(entries),
                "matches": entries[:max_results],
            }

        mnemonic_paren = f"({q})"
        scored: List[tuple[int, Dict[str, str]]] = []
        for entry in entries:
            if cat_filter and cat_filter not in entry["category"].lower():
                continue
            title_l = entry["title"].lower()
            summary_l = entry["summary"].lower()
            score = 0
            if title_l == q or mnemonic_paren in title_l:
                score += 100
            elif q in title_l:
                score += 50
            if q in summary_l:
                score += 15
            if score > 0:
                scored.append((score, entry))

        scored.sort(key=lambda x: (-x[0], len(x[1]["title"])))
        top = [item for _, item in scored[:max_results]]

        return {
            "status": "success",
            "doc_root": self._resolved_root,
            "query": query,
            "total_indexed": len(entries),
            "match_count": len(scored),
            "results": top,
        }

    def get_topic(self, rel_path_or_query: str, max_chars: int = 6000) -> Dict[str, Any]:
        """Reads and extracts plain text from a Studio 5000 Help HTML topic."""
        entries = self._load_index()
        root = self._resolved_root or ""

        target_entry: Optional[Dict[str, str]] = None
        for e in entries:
            if e["rel_path"].lower() == rel_path_or_query.strip().lower():
                target_entry = e
                break

        if target_entry is None:
            res = self.search(rel_path_or_query, max_results=1)
            if not res.get("results"):
                raise FileNotFoundError(f"No Studio 5000 Help topic found matching '{rel_path_or_query}'.")
            target_entry = res["results"][0]

        full_path = os.path.join(root, target_entry["rel_path"].replace("/", os.sep))
        if not os.path.exists(full_path):
            raise FileNotFoundError(f"Help HTML file missing on disk: {full_path}")

        with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
            html_content = f.read()

        extractor = _HTMLTextExtractor()
        extractor.feed(html_content)
        text = extractor.get_text()

        truncated = len(text) > max_chars
        return {
            "status": "success",
            "title": target_entry["title"],
            "category": target_entry["category"],
            "rel_path": target_entry["rel_path"],
            "truncated": truncated,
            "content": text[:max_chars],
        }
