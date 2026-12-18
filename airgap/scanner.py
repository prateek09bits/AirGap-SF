"""Find Salesforce source files in a project folder."""

import os
from dataclasses import dataclass, field
from pathlib import Path

SKIP_DIRS = {
    ".git", ".sfdx", ".sf", "node_modules", "staticresources", "__tests__",
    "reports", "__pycache__", ".idea", ".vscode", "dist", "build",
}
MAX_BYTES = 1_500_000


@dataclass
class SourceFile:
    path: str
    rel: str
    kind: str          # cls | trigger | js | html | flow
    text: str
    lines: list = field(default_factory=list)


def _kind(path, parts):
    name = path.name.lower()
    if name.endswith(".cls"):
        return "cls"
    if name.endswith(".trigger"):
        return "trigger"
    if name.endswith(".flow-meta.xml") or name.endswith(".flow"):
        return "flow"
    in_ui = "lwc" in parts or "aura" in parts
    if name.endswith(".js") and in_ui:
        return "js"
    if name.endswith(".html") and "lwc" in parts:
        return "html"
    return None


def scan(root):
    root = Path(root).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Not a folder: {root}")
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for fname in sorted(filenames):
            p = Path(dirpath) / fname
            rel = p.relative_to(root)
            kind = _kind(p, {x.lower() for x in rel.parts[:-1]})
            if not kind or p.is_symlink():
                continue
            try:
                if p.stat().st_size > MAX_BYTES:
                    continue
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            yield SourceFile(str(p), str(rel).replace("\\", "/"), kind, text, text.splitlines())
