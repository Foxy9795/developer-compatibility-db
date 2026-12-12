import hashlib
import json
import sys
import unittest
from unittest.mock import patch

import test_cli
from test_cli import cmd
from examples.make_demo import wheel
from wheel_relay.model import RelayError, Version, digest, python_full_version_for_audit
from wheel_relay.pylock_audit import audit


class PylockAuditTests(unittest.TestCase):
    setUp = test_cli.WheelRelayTests.setUp
    write_lock = test_cli.WheelRelayTests.write_lock
    do_bundle = test_cli.WheelRelayTests.do_bundle

    def fixture(self, complete=True, dep="relay-alpha==1.0", requires_python=None):
        rows = [wheel(self.wheelhouse, "relay-beta", dep=dep, requires_python=requires_python)]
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

    def test_untagged_python_marker_audits_preserve_raw_evidence(self):
        short = f"{sys.version_info.major}.{sys.version_info.minor}"
        base = f"{short}.16"
        # 'in' is a literal string comparison, so this also checks the marker's copy.
        self.fixture(dep=f'relay-alpha==1.0; python_full_version in "{base}+local"')
        self.write(self.original.replace('created-by = "pip"', f'created-by = "pip"\nrequires-python = ">={short}"'))
        saved = json.loads(self.markers.read_text())
        for suffix in ("", "+local", "+", "++", "+vendor+", ".post1+", "rc1+"):
            with self.subTest(suffix=suffix):
                saved["environment"]["python_full_version"] = base + suffix
                raw = json.dumps(saved).encode("ascii")
                self.markers.write_bytes(raw)
                valid = suffix in ("", "+local", "+")
                expected = 0 if valid else 1
                audited = self.run_audit(expect=expected)
                advisory = cmd("check-deps", "--bundle", self.bundle, "--trusted-lock", self.lock,
                               "--marker-env", self.markers, expect=expected)
                self.assertEqual(self.markers.read_bytes(), raw)
                if valid:
                    for result in (audited, advisory):
                        report = json.loads(result.stdout)
                        self.assertEqual(report["active_dependency_edges"], 1)
                        self.assertIs(report["runtime_proven"], False)
                    self.assertEqual(json.loads(audited.stdout)["marker_env_sha256"], digest(saved))
                else:
                    for result in (audited, advisory):
                        self.assertIn("Invalid version", result.stderr)
                        self.assertEqual(result.stdout, "")

    def test_untagged_python_requires_python_uses_public_release_not_marker_local(self):
        base = f"{sys.version_info.major}.{sys.version_info.minor}.16"
        self.fixture(requires_python=f"=={base}+local")
        saved = json.loads(self.markers.read_text())
        saved["environment"]["python_full_version"] = base + "+"
        self.markers.write_text(json.dumps(saved))
        advisory = cmd("check-deps", "--bundle", self.bundle, "--trusted-lock", self.lock,
                       "--marker-env", self.markers, expect=1)
        self.assertIn(f"Requires-Python =={base}+local excludes {base}", advisory.stderr)

        self.write(self.original.replace('created-by = "pip"', f'created-by = "pip"\nrequires-python = "=={base}+local"'))
        self.assertIn("pylock: requires-python excludes the trusted target", self.run_audit(expect=1).stderr)
        self.write(self.original.replace('created-by = "pip"', f'created-by = "pip"\nrequires-python = "==={base}"'))
        self.assertIn(f"Requires-Python =={base}+local excludes {base}", self.run_audit(expect=1).stderr)

        # Explicit +local transcripts already worked and retain their old semantics.
        saved["environment"]["python_full_version"] = base + "+local"
        self.markers.write_text(json.dumps(saved))
        self.write(self.original.replace('created-by = "pip"', f'created-by = "pip"\nrequires-python = "=={base}+local"'))
        self.run_audit()
        cmd("check-deps", "--bundle", self.bundle, "--trusted-lock", self.lock,
            "--marker-env", self.markers)

    def test_only_unambiguous_final_cpython_suffix_is_normalized(self):
        env = {"implementation_name": "cpython", "python_full_version": "3.12.16+"}
        release, marker = python_full_version_for_audit(env)
        self.assertEqual((str(Version(release)), str(Version(marker))), ("3.12.16", "3.12.16+local"))
        self.assertEqual(env["python_full_version"], "3.12.16+")
        for impl, raw in (("pypy", "3.12.16+"), ("cpython", "3.12+"),
                          ("cpython", "03.12.16+"), ("cpython", "3.12.16+local"),
                          ("cpython", "3.12.16++"), ("cpython", "3.13.0a0+"),
                          ("cpython", "3.13.0b4+"), ("cpython", "3.13.0rc1+"),
                          ("cpython", None)):
            with self.subTest(impl=impl, raw=raw):
                self.assertEqual(python_full_version_for_audit(
                    {"implementation_name": impl, "python_full_version": raw}), (raw, raw))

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
