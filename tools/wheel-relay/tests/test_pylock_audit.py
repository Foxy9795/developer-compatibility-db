import hashlib
import json
import sys
import unittest
from unittest.mock import patch

import test_cli
from test_cli import cmd
from examples.make_demo import wheel
from wheel_relay.model import RelayError
from wheel_relay.pylock_audit import audit


class PylockAuditTests(unittest.TestCase):
    setUp = test_cli.WheelRelayTests.setUp
    write_lock = test_cli.WheelRelayTests.write_lock
    do_bundle = test_cli.WheelRelayTests.do_bundle

    def fixture(self, complete=True):
        rows = [wheel(self.wheelhouse, "relay-beta", dep="relay-alpha==1.0")]
        if complete:
            rows.append(wheel(self.wheelhouse, "relay-alpha"))
        self.write_lock(*rows)
        self.do_bundle()
        self.pylock = self.base / "pylock.toml"
        self.markers = self.base / "markers.json"
        cmd("marker-env", "--output", self.markers)
        parts = ['lock-version = "1.0"\ncreated-by = "pip"\n']
        for row in rows:
            filename = row["name"].replace("-", "_") + "-1.0-py3-none-any.whl"
            parts.append(
                f'\n[[packages]]\nname = "{row["name"]}"\nversion = "1.0"\n'
                f'[[packages.wheels]]\nname = "{filename}"\n'
                f'url = "https://example.invalid/{filename}"\n'
                f'size = {(self.wheelhouse / filename).stat().st_size}\n'
                f'[packages.wheels.hashes]\nsha256 = "{row["sha256"][0]}"\n'
            )
        self.original = "".join(parts)
        self.write(self.original)

    def write(self, content):
        self.pylock.write_bytes(content.encode("ascii"))

    def run_audit(self, *, expect=0):
        return cmd("check-pylock", "--bundle", self.bundle, "--pylock", self.pylock,
                   "--target", self.target, "--marker-env", self.markers, expect=expect)

    def test_complete_read_only_audit(self):
        self.fixture()
        before = {p: p.read_bytes() for p in self.base.rglob("*") if p.is_file()}
        expected = json.loads(self.run_audit().stdout)
        self.assertEqual(expected["scope"], "pep751-single-target-wheel-only-base-metadata")
        self.assertEqual(expected["active_dependency_edges"], 1)
        self.assertEqual(expected["wheels"], 2)
        self.assertIs(expected["runtime_proven"], False)
        self.assertEqual(expected["pylock_sha256"], hashlib.sha256(self.pylock.read_bytes()).hexdigest())
        self.assertEqual([m["file"] for m in expected["files"]],
                         ["relay_alpha-1.0-py3-none-any.whl", "relay_beta-1.0-py3-none-any.whl"])
        self.assertEqual({p: p.read_bytes() for p in self.base.rglob("*") if p.is_file()}, before)

    def test_incomplete_lock_does_not_prove_closure(self):
        self.fixture(complete=False)
        cmd("verify", "--bundle", self.bundle, "--trusted-lock", self.lock)
        result = self.run_audit(expect=1)
        self.assertIn("relay-beta: missing required relay-alpha", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_unsupported_locator_or_ambiguous_lock(self):
        self.fixture()
        for text, message in (
            (self.original.replace('created-by = "pip"', 'created-by = "pip"\nextras = ["test"]'),
             "extras is not supported"),
            (self.original.replace('version = "1.0"\n[[packages.wheels]]',
                                   'version = "1.0"\nmarker = "sys_platform"\n[[packages.wheels]]', 1),
             "unsupported fields"),
            (self.original + self.original[self.original.index("[[packages]]"):],
             "Duplicate normalized package name"),
            (self.original + '\n[[packages.wheels]]\nname = "relay_alpha-1.0-py3-none-any.whl"\n',
             "exactly one named wheel"),
            (self.original.replace('https://example.invalid/', 'http://example.invalid/', 1),
             "HTTPS artifact locator"),
            (self.original.replace('lock-version = "1.0"', 'lock-version = "1.0"\nlock-version = "1.0"'),
             "Cannot overwrite"),
        ):
            with self.subTest(message=message):
                self.write(text)
                result = self.run_audit(expect=1)
                self.assertIn(message, result.stderr)
                self.assertEqual(result.stdout, "")

    def test_toml_nesting_failure_is_controlled(self):
        self.fixture()
        depth = sys.getrecursionlimit() + 200
        self.write("nested = " + "[" * depth + "0" + "]" * depth + "\n" + self.original)
        result = self.run_audit(expect=1)
        self.assertEqual(result.stdout, "")
        self.assertIn("FAILED:", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

        saved = json.loads(self.markers.read_text())
        target = json.loads(self.target.read_text())
        with patch("tomllib.loads", side_effect=RecursionError):
            with self.assertRaisesRegex(RelayError, "pylock TOML nesting exceeds the parser limit"):
                audit(self.bundle, self.pylock, target, saved)

    def test_filename_size_hash_and_target_are_bound(self):
        self.fixture()
        filename = "relay_alpha-1.0-py3-none-any.whl"
        size = (self.wheelhouse / filename).stat().st_size
        for text, message in (
            (self.original.replace(f'name = "{filename}"', 'name = "relay_alpha-1.0-1-py3-none-any.whl"'),
             "bundle wheel filename differs"),
            (self.original.replace(f"size = {size}\n", f"size = {size + 1}\n"), "size differs"),
            (self.original.replace(hashlib.sha256((self.wheelhouse / filename).read_bytes()).hexdigest(), "0"*64),
             "independent trusted lock"),
        ):
            with self.subTest(message=message):
                self.write(text)
                result = self.run_audit(expect=1)
                self.assertIn(message, result.stderr)
                self.assertEqual(result.stdout, "")
        self.write(self.original)
        markers = json.loads(self.markers.read_text())
        markers["target_sha256"] = "0" * 64
        self.markers.write_text(json.dumps(markers))
        self.assertIn("marker evidence does not match", self.run_audit(expect=1).stderr)


if __name__ == "__main__":
    unittest.main()
