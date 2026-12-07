import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BASE = json.loads((ROOT / "examples" / "before.json").read_text(encoding="utf-8"))


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.baseline = self.folder / "old.json"
        self.candidate = self.folder / "new.json"
        self.policy = self.folder / "policy.json"

    def write(self, file, value):
        file.write_text(json.dumps(value), encoding="utf-8")

    def run_gate(self, output="json", policy=False):
        args = ["--policy", str(self.policy)] if policy else []
        process = subprocess.run([sys.executable, "-B", str(ROOT / "api_breakcheck.py"),
                                  str(self.baseline), str(self.candidate), "--format", output, *args],
                                 text=True, capture_output=True, check=False)
        self.assertEqual(process.stderr, "")
        return process.returncode, json.loads(process.stdout) if output == "json" else process.stdout

    def responses(self, value):
        document = copy.deepcopy(BASE)
        document["paths"]["/items"]["post"]["responses"] = value
        return document

    @staticmethod
    def reply(kind="string", header=None):
        value = {"description": "Response", "content":
                 {"application/json": {"schema": {"type": kind}}}}
        if header is not None:
            value["headers"] = header
        return value

    def approve(self, report, ids):
        self.write(self.policy, {
            "report_version": 1, "baseline_sha256": report["baseline_sha256"],
            "candidate_sha256": report["candidate_sha256"],
            "approvals": [{"id": i, "reason": "Reviewed with integration owner"} for i in ids],
        })

    def test_exact_selector_shadows_range(self):
        self.write(self.baseline, self.responses({"2XX": self.reply(), "default": self.reply()}))
        self.write(self.candidate, self.responses({"2XX": self.reply(), "201": self.reply("object"),
                                                   "default": self.reply()}))
        code, report = self.run_gate()
        self.assertEqual(code, 1)
        issues = {(i["rule"], i["location"]) for i in report["issues"]}
        self.assertIn(("response-schema", "POST /items response 201 (2XX to 201) application/json"), issues)

    def test_range_shadows_default_and_groups_all_codes(self):
        self.write(self.baseline, self.responses({"default": self.reply()}))
        self.write(self.candidate, self.responses({"4XX": self.reply("object"),
                                                   "default": self.reply()}))
        code, report = self.run_gate()
        self.assertEqual(code, 1)
        issues = [i for i in report["issues"] if i["rule"] == "response-schema"]
        self.assertEqual(len(issues), 1)
        self.assertIn("400-499 (default to 4XX)", issues[0]["location"])

    def test_identical_fallbacks_pass(self):
        responses = {"201": self.reply("boolean"), "2XX": self.reply(), "default": self.reply("integer")}
        self.write(self.baseline, self.responses(responses))
        self.write(self.candidate, self.responses(dict(reversed(list(responses.items())))))
        self.assertEqual(self.run_gate()[0], 0)

    def test_removed_exact_cannot_hide_fallback_regression(self):
        self.write(self.baseline, self.responses({"2XX": self.reply(), "201": self.reply("boolean")}))
        self.write(self.candidate, self.responses({"2XX": self.reply()}))
        code, report = self.run_gate()
        self.assertEqual(code, 1)
        self.assertEqual({i["rule"] for i in report["issues"]}, {"response-removed", "response-schema"})

    def test_required_response_headers_and_case(self):
        h = {"required": True, "schema": {"type": "string", "enum": ["ok"]}}
        self.write(self.baseline, self.responses({"201": self.reply(header={"X-State": h})}))
        self.write(self.candidate, self.responses({"201": self.reply(header={"x-state": h})}))
        self.assertEqual(self.run_gate()[0], 0)
        h2 = {"schema": {"type": "string", "enum": ["ok", "stale"]}}
        self.write(self.candidate, self.responses({"201": self.reply(header={"x-state": h2})}))
        code, report = self.run_gate()
        self.assertEqual(code, 1)
        self.assertEqual({i["rule"] for i in report["issues"]},
                         {"response-header-optional", "response-header-schema"})

    def test_duplicate_header_and_unknown_range_are_not_checked(self):
        h = {"schema": {"type": "string"}}
        self.write(self.baseline, self.responses({"201": self.reply()}))
        self.write(self.candidate, self.responses({"201": self.reply(header={"X-State": h, "x-state": h})}))
        self.assertEqual(self.run_gate()[0], 2)
        self.write(self.candidate, self.responses({"7XX": self.reply()}))
        self.assertEqual(self.run_gate()[0], 2)

    def test_approval_binding_partial_and_drift(self):
        self.write(self.baseline, self.responses({"2XX": self.reply()}))
        self.write(self.candidate, self.responses({"2XX": self.reply(), "201": self.reply("object")}))
        code, report = self.run_gate()
        self.assertEqual(code, 1)
        ids = [i["id"] for i in report["issues"]]
        self.approve(report, ids[:1])
        code, partial = self.run_gate(policy=True)
        self.assertEqual(code, 1)
        self.assertEqual(len(partial["approved"]), 1)
        self.assertEqual(len(partial["issues"]), len(ids) - 1)
        self.approve(report, ids)
        code, accepted = self.run_gate(policy=True)
        self.assertEqual(code, 0)
        self.assertEqual(len(accepted["approved"]), len(ids))
        with self.candidate.open("a") as file:
            file.write("\n")
        self.assertEqual(self.run_gate(policy=True)[0], 2)

    def test_unrecognized_duplicate_and_blank_approvals_refused(self):
        self.write(self.baseline, self.responses({"201": self.reply()}))
        self.write(self.candidate, self.responses({"201": self.reply("object")}))
        _, report = self.run_gate()
        known = report["issues"][0]["id"]
        for ids in ([known, known], ["not-a-real-id"]):
            self.approve(report, ids)
            self.assertEqual(self.run_gate(policy=True)[0], 2)
        self.approve(report, [known])
        doc = json.loads(self.policy.read_text(encoding="utf-8"))
        doc["approvals"][0]["reason"] = "  "
        self.write(self.policy, doc)
        self.assertEqual(self.run_gate(policy=True)[0], 2)

    def test_markdown_evidence_escapes_input_and_lists_hashes(self):
        old = self.responses({"201": self.reply()})
        old["paths"]["/<script>"] = old["paths"].pop("/items")
        self.write(self.baseline, old)
        self.write(self.candidate, self.responses({"201": self.reply()}))
        code, markdown = self.run_gate(output="markdown")
        self.assertEqual(code, 1)
        self.assertIn("Baseline SHA-256", markdown)
        self.assertIn("&lt;script&gt;", markdown)
        self.assertNotIn("<script>", markdown)
        self.assertIn("Open findings (1)", markdown)


if __name__ == "__main__":
    unittest.main()
