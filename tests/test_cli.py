import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1] / "envcheck.py"
SECRET = "TEST_VALUE_MUST_NOT_APPEAR_bfc3"
# Preserve only the Windows runtime path, not the real shell configuration.
RUNTIME_ENV = {"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" and "SystemRoot" in os.environ else {}


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.contract = self.root / "contract.env"
        self.contract.write_text("APP_TOKEN=\nAPP_PORT=8080\n", encoding="utf-8")
        self.actual = self.root / "input.env"

    def run_cli(self, *args, env=None):
        return subprocess.run(
            [sys.executable, str(APP), str(self.contract), *map(str, args)],
            capture_output=True, text=True, encoding="utf-8", env=RUNTIME_ENV if env is None else env, cwd=self.root,
        )

    def dotenv(self, text, *args):
        self.actual.write_text(text, encoding="utf-8")
        return self.run_cli("--dotenv", self.actual, *args)

    def test_good_file_and_untouched(self):
        body = f"APP_PORT=8000\nAPP_TOKEN='{SECRET}'\n"
        result = self.dotenv(body, "--require-nonempty")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "Contract matched.")
        self.assertEqual(self.actual.read_text(encoding="utf-8"), body)

    def test_missing_and_empty_json(self):
        result = self.dotenv("APP_TOKEN= # no value\n", "--require-nonempty", "--format", "json")
        data = json.loads(result.stdout)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["status"], "mismatch")
        self.assertEqual([(i["key"], i["code"]) for i in data["issues"]],
                         [("APP_PORT", "missing"), ("APP_TOKEN", "empty")])

    def test_presence_not_value_equality(self):
        result = self.dotenv("APP_TOKEN=\nAPP_PORT=12345\n")
        self.assertEqual(result.returncode, 0)

    def test_duplicate_suppresses_comparison_and_values(self):
        result = self.dotenv(f"APP_TOKEN={SECRET}\nAPP_TOKEN={SECRET}2\n")
        self.assertEqual(result.returncode, 2)
        self.assertIn("first declaration: line 1", result.stdout)
        self.assertNotIn("APP_PORT", result.stdout)
        self.assertNotIn(SECRET, result.stdout + result.stderr)

    def test_file_extras_warning_and_error(self):
        body = f"APP_PORT=8000\nAPP_TOKEN=x\nAPP_TYPO={SECRET}\n"
        warning = self.dotenv(body)
        strict = self.dotenv(body, "--extras", "error", "--format", "json")
        self.assertEqual(warning.returncode, 0)
        self.assertIn("WARNING dotenv:3: APP_TYPO", warning.stdout)
        self.assertEqual(strict.returncode, 1)
        self.assertEqual(json.loads(strict.stdout)["issues"][0]["key"], "APP_TYPO")
        self.assertNotIn(SECRET, warning.stdout + strict.stdout + strict.stderr)

    def test_export_comments_bom_crlf_and_literal_hash(self):
        self.actual.write_bytes(("\ufeff# sample\r\nexport APP_PORT = \"8020\"  # comment\r\n"
                                 "APP_TOKEN = '#not-a-comment'\r\n").encode("utf-8"))
        result = self.run_cli("--dotenv", self.actual, "--require-nonempty")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_double_quote_escape_and_unquoted_hash(self):
        result = self.dotenv('APP_TOKEN="x\\"y" # comment\nAPP_PORT=80#literal\n', "--require-nonempty")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_malformed_secret_line_is_not_echoed(self):
        result = self.dotenv(f"APP_TOKEN='{SECRET}\ninvalid-name={SECRET}\n", "--format", "json")
        self.assertEqual(result.returncode, 2)
        data = json.loads(result.stdout)
        self.assertEqual([i["line"] for i in data["issues"]], [1, 2])
        self.assertNotIn(SECRET, result.stdout + result.stderr)

    def test_bad_encoding_and_missing_paths(self):
        self.actual.write_bytes(b"\xff\xff")
        result = self.run_cli("--dotenv", self.actual, "--format", "json")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["issues"][0]["code"], "encoding")
        result = self.run_cli("--dotenv", self.root / SECRET)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(SECRET, result.stdout + result.stderr)

    def test_contract_duplicate_and_empty(self):
        self.contract.write_text(f"APP_PORT={SECRET}\nAPP_PORT=\n", encoding="utf-8")
        result = self.dotenv("APP_PORT=80\n")
        self.assertEqual(result.returncode, 2)
        self.assertIn("contract:2", result.stdout)
        self.assertNotIn(SECRET, result.stdout + result.stderr)
        self.contract.write_text("# no keys\n", encoding="utf-8")
        result = self.dotenv("APP_PORT=80\n")
        self.assertEqual(result.returncode, 2)
        self.assertIn("no keys declared", result.stdout)

    def test_process_mode_ignores_ambient_names_by_default(self):
        env = dict(RUNTIME_ENV, APP_TOKEN=SECRET, APP_PORT="8000", OTHER_TEMP_KEY=SECRET)
        result = self.run_cli("--process", "--format", "json", env=env)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["issues"], [])
        self.assertNotIn(SECRET, result.stdout + result.stderr)

    def test_process_extra_reporting_is_scoped(self):
        env = dict(RUNTIME_ENV, APP_TOKEN=SECRET, APP_PORT="80", APP_MISSPELT=SECRET, OTHER_TEMP_KEY=SECRET)
        scoped = self.run_cli("--process", "--extras", "error", "--prefix", "APP_", env=env)
        unscoped = self.run_cli("--process", "--extras", "error", env=env)
        self.assertEqual(scoped.returncode, 1)
        self.assertIn("APP_MISSPELT", scoped.stdout)
        self.assertNotIn("OTHER_TEMP_KEY", scoped.stdout)
        self.assertNotIn(SECRET, scoped.stdout + scoped.stderr)
        self.assertEqual(unscoped.returncode, 2)


if __name__ == "__main__":
    unittest.main()
