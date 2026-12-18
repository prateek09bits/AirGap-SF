import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from airgap import ai, report  # noqa: E402
from airgap.engine import audit  # noqa: E402
from airgap.skills import extract_sections, load_skills  # noqa: E402

SAMPLE = ROOT / "tests" / "sample_sf_project"


def found(result):
    return {(f.check_id, Path(f.file).name) for f in result.findings}


class RuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = audit(SAMPLE)
        cls.found = found(cls.result)

    def test_expected_findings(self):
        expected = {
            ("APEX-001", "BadAccountService.cls"), ("APEX-002", "BadAccountService.cls"),
            ("APEX-003", "BadAccountService.cls"), ("APEX-004", "BadAccountService.cls"),
            ("APEX-005", "BadAccountService.cls"), ("APEX-006", "BadAccountService.cls"),
            ("APEX-007", "BadAccountService.cls"), ("APEX-008", "BadAccountService.cls"),
            ("APEX-010", "BadAccountService.cls"), ("APEX-011", "BadAccountService.cls"),
            ("APEX-013", "AccountTrigger.trigger"),
            ("TEST-001", "BadAccountServiceTest.cls"), ("TEST-003", "BadAccountServiceTest.cls"),
            ("TEST-002", "NoAssertTest.cls"),
            ("LWC-001", "badComp.js"), ("LWC-002", "badComp.js"), ("LWC-003", "badComp.js"),
        }
        self.assertTrue(expected <= self.found, expected - self.found)

    def test_clean_class_has_no_findings(self):
        self.assertFalse([f for f in self.result.findings if f.file.endswith("GoodAccountService.cls")])

    def test_comments_are_ignored(self):
        lines = {f.line for f in self.result.findings if f.file.endswith("BadAccountService.cls")}
        self.assertNotIn(23, lines)                                   # the commented-out loop
        self.assertEqual(sum(1 for f in self.result.findings if f.check_id == "LWC-001"), 1)

    def test_every_finding_cites_salesforce(self):
        for f in self.result.findings:
            self.assertTrue(f.sf_ref and f.snippet, f)

    def test_reports_render(self):
        self.assertIn("AirGap-SF audit report", report.to_markdown(self.result))
        self.assertIn("<!doctype html>", report.to_html(self.result))
        self.assertEqual(json.loads(report.to_json(self.result))["files_scanned"], 6)

    def test_html_escapes_code(self):
        self.result.findings[0].snippet = "<script>alert(1)</script>"
        self.assertNotIn("<script>alert", report.to_html(self.result))


class SkillTests(unittest.TestCase):
    def test_salesforce_skills_load(self):
        skills, warns = load_skills(ROOT / "skills")
        self.assertEqual(warns, [])
        for name in ("platform-apex-generate", "platform-apex-test-generate", "experience-lwc-security-validate"):
            self.assertIn(name, skills)

    def test_section_extraction(self):
        skills, _ = load_skills(ROOT / "skills")
        text = extract_sections(skills["platform-apex-generate"].body, ai.APEX_SECTIONS)
        self.assertIn("Place all SOQL outside loops", text)
        self.assertNotIn("Naming Conventions", text)


class AITests(unittest.TestCase):
    def test_remote_endpoint_refused(self):
        with self.assertRaises(ai.AIError):
            ai.validate_config(ai.AIConfig(base_url="https://api.example.com/v1", provider="openai"))
        ai.validate_config(ai.AIConfig(base_url="https://api.example.com/v1", provider="openai", allow_remote=True))

    def test_cloud_models_refused_even_with_allow_remote(self):
        for m in ("gpt-oss:120b-cloud", "qwen3-coder:480b:cloud"):
            with self.assertRaises(ai.AIError):
                ai.validate_config(ai.AIConfig(model=m, allow_remote=True))

    def test_local_default_ok(self):
        ai.validate_config(ai.AIConfig())

    def test_hallucinated_findings_are_discarded(self):
        reply = json.dumps({"findings": [
            {"guideline": "Avoid System.debug()", "line": 4, "evidence": "System.debug('syncing ' + accId);",
             "explanation": "debug left", "suggested_fix": "remove", "severity": "low"},
            {"guideline": "made up", "line": 2, "evidence": "this code does not exist anywhere", "severity": "high"},
        ]})
        with mock.patch.object(ai, "chat", return_value=reply):
            result = audit(SAMPLE, ai_cfg=ai.AIConfig())
        self.assertGreaterEqual(result.ai_discarded, 1)
        self.assertFalse([f for f in result.findings if f.source == "ai" and "made up" in f.title])
        self.assertIn("rules + AI", result.mode)

    def test_ai_does_not_duplicate_rule_findings(self):
        reply = json.dumps({"findings": [{"guideline": "x", "line": 9, "evidence": "[SELECT Id FROM Contact", "severity": "high"}]})
        with mock.patch.object(ai, "chat", return_value=reply):
            result = audit(SAMPLE, ai_cfg=ai.AIConfig())
        self.assertFalse([f for f in result.findings if f.source == "ai" and f.file.endswith("BadAccountService.cls") and abs(f.line - 9) <= 1])

    def test_flagged_scope_reviews_fewer_files(self):
        with mock.patch.object(ai, "chat", return_value='{"findings":[]}'):
            everything = audit(SAMPLE, ai_cfg=ai.AIConfig(), ai_scope="all")
            flagged = audit(SAMPLE, ai_cfg=ai.AIConfig(), ai_scope="flagged")
        self.assertLessEqual(flagged.ai_files_reviewed, everything.ai_files_reviewed)
        self.assertEqual(flagged.ai_files_reviewed, 5)   # the clean class is skipped

    def test_cancel_stops_audit(self):
        from airgap.engine import Cancelled

        def stop(*args):
            raise Cancelled()
        with self.assertRaises(Cancelled):
            audit(SAMPLE, progress=stop)

    def test_garbage_model_output_is_safe(self):
        with mock.patch.object(ai, "chat", return_value="sorry I cannot do that"):
            result = audit(SAMPLE, ai_cfg=ai.AIConfig())
        self.assertEqual([f for f in result.findings if f.source == "ai"], [])


if __name__ == "__main__":
    unittest.main()
