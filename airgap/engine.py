"""Run an audit: scan files, apply checks, optionally ask a local/own AI model."""

from pathlib import Path

from . import scanner
from .checks import CHECKS, is_test
from .models import SEVERITY_ORDER, Finding, Result
from .skills import load_skills

DEFAULT_SKILLS = Path(__file__).resolve().parent.parent / "skills"


def _snippet(src, line):
    if 1 <= line <= len(src.lines):
        return src.lines[line - 1].strip()[:300]
    return ""


def audit(project_path, extra_skills=None, ai_cfg=None, progress=None):
    """Audit a Salesforce project folder. `ai_cfg` (airgap.ai.AIConfig) turns on AI mode."""
    folders = [DEFAULT_SKILLS] + ([Path(extra_skills)] if extra_skills else [])
    skills, warnings = load_skills(*folders)
    result = Result(root=str(Path(project_path).resolve()), skills_loaded=sorted(skills), warnings=warnings)

    sources = list(scanner.scan(project_path))
    result.files_scanned = len(sources)

    # 1) Deterministic checks (always on)
    for src in sources:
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
        for n, src in enumerate(sources, 1):
            if progress:
                progress(f"AI reviewing {src.rel} ({n}/{len(sources)})")
            guidance = ai.guidance_for(src, skills)
            if not guidance:
                continue
            found, discarded = ai.review_file(ai_cfg, src, guidance, result.findings)
            result.findings.extend(found)
            result.ai_discarded += discarded
            result.ai_files_reviewed += 1

    result.findings.sort(key=lambda f: (-SEVERITY_ORDER[f.severity], f.file, f.line))
    return result
