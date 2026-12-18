"""Run an audit: scan files, apply checks, optionally ask a local/own AI model."""

from pathlib import Path

from . import scanner
from .checks import CHECKS
from .models import SEVERITY_ORDER, Finding, Result
from .skills import load_skills

DEFAULT_SKILLS = Path(__file__).resolve().parent.parent / "skills"


class Cancelled(Exception):
    """Raised from a progress callback to stop an audit."""


def _snippet(src, line):
    if 1 <= line <= len(src.lines):
        return src.lines[line - 1].strip()[:300]
    return ""


def audit(project_path, extra_skills=None, ai_cfg=None, progress=None, ai_scope="all"):
    """Audit a Salesforce project folder.

    ai_cfg   - airgap.ai.AIConfig turns on AI review (default: off).
    ai_scope - "all" files, or "flagged" = only files the rule checks already flagged (faster).
    progress - optional callback(stage, done, total, current_file); may raise Cancelled.
    """
    tick = progress or (lambda *a: None)
    folders = [DEFAULT_SKILLS] + ([Path(extra_skills)] if extra_skills else [])
    skills, warnings = load_skills(*folders)
    result = Result(root=str(Path(project_path).resolve()), skills_loaded=sorted(skills), warnings=warnings)

    tick("scan", 0, 0, "")
    sources = list(scanner.scan(project_path))
    result.files_scanned = len(sources)

    # 1) Deterministic checks (always on)
    for n, src in enumerate(sources, 1):
        tick("rules", n - 1, len(sources), src.rel)
        for check in CHECKS:
            if src.kind not in check.kinds:
                continue
            try:
                hits = check.fn(src)
            except Exception as exc:  # a bad file must never stop the audit
                result.warnings.append(f"{check.id} failed on {src.rel}: {exc}")
                continue
            for line, message in hits:
                result.findings.append(Finding(
                    check_id=check.id, title=check.title, severity=check.severity,
                    file=src.rel, line=line, snippet=_snippet(src, line),
                    message=message, sf_ref=check.sf_ref, fix=check.fix, source="rule"))

    # 2) Optional AI review against the Salesforce skills
    if ai_cfg is not None:
        from . import ai  # imported lazily: the no-AI path never loads networking code
        ai.validate_config(ai_cfg)
        result.mode = f"rules + AI ({ai_cfg.provider}: {ai_cfg.model})"
        flagged = {f.file for f in result.findings}
        todo = [(s, ai.guidance_for(s, skills)) for s in sources if ai_scope != "flagged" or s.rel in flagged]
        todo = [(s, g) for s, g in todo if g]
        for n, (src, guidance) in enumerate(todo, 1):
            tick("ai", n - 1, len(todo), src.rel)
            found, discarded = ai.review_file(ai_cfg, src, guidance, result.findings)
            result.findings.extend(found)
            result.ai_discarded += discarded
            result.ai_files_reviewed += 1

    tick("done", 1, 1, "")
    result.findings.sort(key=lambda f: (-SEVERITY_ORDER[f.severity], f.file, f.line))
    return result
