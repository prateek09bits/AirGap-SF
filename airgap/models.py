from dataclasses import dataclass, field

SEVERITY_ORDER = {"info": 0, "low": 1, "medium": 2, "high": 3}


@dataclass
class Skill:
    """A Salesforce-format skill: a folder with SKILL.md (name/description header)."""
    name: str
    description: str
    body: str
    path: str  # path to SKILL.md

    @property
    def folder(self):
        from pathlib import Path
        return Path(self.path).parent


@dataclass
class Finding:
    check_id: str
    title: str
    severity: str
    file: str
    line: int
    snippet: str
    message: str
    sf_ref: str          # which Salesforce skill / rule this comes from
    fix: str = ""
    source: str = "rule"  # "rule" (no AI) or "ai"


@dataclass
class Result:
    root: str
    files_scanned: int = 0
    findings: list = field(default_factory=list)
    skills_loaded: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    mode: str = "rules only (no AI)"
    ai_discarded: int = 0
    ai_files_reviewed: int = 0
