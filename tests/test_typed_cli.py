import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "envcheck.py"
BASE = {"version": 1, "keys": {"APP_PORT": {"type": "integer", "min": 1, "max": 10},
                              "APP_SECRET": {"type": "string"},
                              "APP_TAG": {"type": "enum", "choices": ["a#b", "prod"], "required": False}}}


class TypedCli(unittest.TestCase):
    def setUp(self):
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.root = Path(base.name)
        self.policy = self.write("policy.json", json.dumps(BASE))

    def write(self, name, value):
        path = self.root / name
        path.write_bytes(value.encode("utf-8"))
        return path

    def run_cli(self, *args, code, env=None):
        keep = {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP"}
        inherited = {k: v for k, v in os.environ.items() if k.upper() in keep}
        result = subprocess.run([sys.executable, str(CLI), "typed", str(self.policy),
                                 "--format", "json", *map(str, args)],
                                capture_output=True, text=True, timeout=8,
                                env=inherited | (env or {}))
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertNotIn(str(self.root), result.stdout)
        self.assertNotIn("private-canary", result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_pass_with_optional_and_quoted_literals(self):
        staging = self.write("stage", 'APP_PORT=1\r\nAPP_SECRET="private-canary" # comment\r\nAPP_TAG="a#b"\r\n')
        prod = self.write("prod", "APP_PORT=10\nAPP_SECRET=private-canary\n")
        report = self.run_cli("--env", f"stage={staging}", "--env", f"prod={prod}", code=0)
        self.assertEqual(report["presence_drift"][0],
                         {"key": "APP_TAG", "present_in": ["stage"], "missing_in": ["prod"], "severity": "warning"})
        self.assertEqual(report["sources"][0]["declared_present"], 3)

    def test_drift_error_and_ignore(self):
        staging = self.write("stage", "APP_PORT=2\nAPP_SECRET=private-canary\nAPP_TAG=prod\n")
        prod = self.write("prod", "APP_PORT=3\nAPP_SECRET=private-canary\n")
        args = ("--env", f"stage={staging}", "--env", f"prod={prod}")
        self.assertEqual(self.run_cli(*args, "--drift", "error", code=1)["status"], "mismatch")
        self.assertEqual(self.run_cli(*args, "--drift", "ignore", code=0)["presence_drift"], [])

    def test_missing_required_and_wrong_type_bound_enum_extra(self):
        stage = self.write("stage", "APP_PORT=011\nAPP_TAG=private-canary\nAPP_SECRT=private-canary\n")
        report = self.run_cli("--env", f"stage={stage}", "--extras", "error", code=1)
        self.assertEqual({item["code"] for item in report["issues"]},
                         {"missing", "type-integer", "enum", "undeclared"})
        stage = self.write("again", "APP_PORT=11\nAPP_SECRET=private-canary\n")
        self.assertEqual(self.run_cli("--env", f"stage={stage}", code=1)["issues"][0]["code"], "above-max")

    def test_duplicate_and_syntax_are_invalid_and_value_free(self):
        stage = self.write("stage", "APP_PORT=3\nAPP_PORT=private-canary\nAPP_SECRET=\"private-canary\n")
        report = self.run_cli("--env", f"stage={stage}", code=2)
        self.assertEqual([item["code"] for item in report["issues"]], ["duplicate", "syntax"])
        self.assertEqual(report["sources"][0]["status"], "invalid")

    def test_duplicate_and_malformed_policies_fail_safely(self):
        for contents, code in [
            ('{"version":1,"version":2,"keys":{}}', "duplicate-json-key"),
            ("private-canary", "policy-invalid-json"),
            ('{"version":1,"keys":{"APP_X":{"type": ["string"]}}}', "policy-unknown-type"),
            ('{"version":1,"keys":{"APP_X":{"type":"integer","min":null}}}', "policy-invalid-bound"),
        ]:
            with self.subTest(contents=contents):
                self.write("policy.json", contents)
                result = self.run_cli("--env", "stage=ignored", code=2)
                self.assertEqual(result["issues"][0]["code"], code)

    def test_process_is_opt_in_and_prefix_scoped(self):
        env = {"APP_PORT": "3", "APP_SECRET": "private-canary", "APP_UNKNOWN": "private-canary",
               "OTHER_SECRET": "private-canary"}
        report = self.run_cli("--process", "ci", "--extras", "warn", "--prefix", "APP_", env=env, code=0)
        self.assertEqual([i["key"] for i in report["issues"]], ["APP_UNKNOWN"])
        self.assertEqual(report["issues"][0]["severity"], "warning")

    def test_decimal_operator_and_boolean(self):
        self.write("policy.json", '{"version":1,"keys":{"RATE":{"type":"number","min":0.1,"max":0.25},"ON":{"type":"boolean","allow_empty":true}}}')
        stage = self.write("stage", 'RATE=0.25000000000000001\nON=""\n')
        result = self.run_cli("--env", f"stage={stage}", code=1)
        self.assertEqual([i["code"] for i in result["issues"]], ["above-max"])
        for raw in ("NaN", "Infinity", "1e9999999999999999999999999"):
            stage = self.write("stage", f"RATE={raw}\nON=True\n")
            result = self.run_cli("--env", f"stage={stage}", code=1)
            self.assertEqual({i["code"] for i in result["issues"]}, {"type-number", "type-boolean"})

    def test_documented_examples(self):
        self.policy = ROOT / "examples" / "typed-policy.json"
        stage = ROOT / "examples" / "typed-staging.env.example"
        for other, code in [("typed-production.env.example", 0), ("typed-broken.env.example", 1)]:
            report = self.run_cli("--env", f"stage={stage}", "--env", f"release={ROOT / 'examples' / other}",
                                  "--drift", "error", "--extras", "error", code=code)
            self.assertNotIn("demo-not-a-real-credential", repr(report))


if __name__ == "__main__":
    unittest.main()
