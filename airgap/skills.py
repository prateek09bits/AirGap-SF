"""Load Salesforce-format skills (folders containing SKILL.md).

AirGap-SF writes no best practices of its own: the guidance comes from skills in the
same format Salesforce publishes (https://github.com/forcedotcom/sf-skills). The copy in
skills/salesforce/ is unmodified. Anyone can add more folders with --skills.
"""

import re
from pathlib import Path

from .models import Skill

_HEADER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.S)
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")


def parse_skill(path):
    text = Path(path).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    m = _HEADER.match(text)
    if not m:
        return None
    head, body = m.group(1), m.group(2)
    name = re.search(r"^name:\s*(.+?)\s*$", head, re.M)
    desc = re.search(r"^description:\s*(.+?)\s*$", head, re.M)
    if not name:
        return None
    strip = lambda s: s.strip().strip("\"'")
    return Skill(
        name=strip(name.group(1)),
        description=strip(desc.group(1)) if desc else "",
        body=body.strip(),
        path=str(path),
    )


def load_skills(*folders):
    """Return ({name: Skill}, warnings). Later folders override earlier ones."""
    skills, warnings = {}, []
    for folder in folders:
        folder = Path(folder)
        if not folder.is_dir():
            warnings.append(f"Skills folder not found: {folder}")
            continue
        for p in sorted(folder.rglob("SKILL.md")):
            skill = parse_skill(p)
            if skill is None:
                warnings.append(f"Skipped {p}: no valid name in header")
                continue
            if skill.name in skills:
                warnings.append(f"Skill '{skill.name}' from {p} overrides {skills[skill.name].path}")
            skills[skill.name] = skill
    return skills, warnings


def extract_sections(body, titles):
    """Return the text of the markdown sections (any level) whose heading is in `titles`.

    A section runs until the next heading of the same or higher level.
    """
    wanted = set(titles)
    out, capture_level = [], None
    for line in body.splitlines():
        m = _HEADING.match(line)
        if m:
            level, title = len(m.group(1)), m.group(2)
            if capture_level is not None and level <= capture_level:
                capture_level = None
            if capture_level is None and title in wanted:
                capture_level = level
        if capture_level is not None:
            out.append(line)
    return "\n".join(out).strip()
