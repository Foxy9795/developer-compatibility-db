import json

import unittest

import test_cli
from test_cli import cmd, wheel


class DependencyAuditTests(unittest.TestCase):
    setUp = test_cli.WheelRelayTests.setUp
    write_lock = test_cli.WheelRelayTests.write_lock
    do_bundle = test_cli.WheelRelayTests.do_bundle
    do_verify = test_cli.WheelRelayTests.do_verify
    make_valid = test_cli.WheelRelayTests.make_valid
    def capture_environment(self, windows=False):
        self.marker_path = self.base / "markers.json"
        cmd("marker-env", "--output", self.marker_path)
        if windows:
            from wheel_relay.model import digest
            profile = json.loads(self.target.read_text())
            # Deliberately controlled foreign profile, not a native Windows capture.
            profile.update(platform="win-amd64", tags=["cp312-cp312-win_amd64", "py3-none-any"])
            self.target.write_text(json.dumps(profile))
            saved = json.loads(self.marker_path.read_text())
            saved.update(target_sha256=digest(profile))
            saved["environment"].update(sys_platform="win32", os_name="nt", platform_system="Windows",
                                        platform_machine="AMD64")
            self.marker_path.write_text(json.dumps(saved))

    def audit(self, expect=0):
        return cmd("check-deps", "--bundle", self.bundle, "--trusted-lock", self.lock,
                   "--marker-env", self.marker_path, expect=expect)

    def test_native_existing_demo_passes_and_is_not_runtime_proof(self):
        self.capture_environment()
        self.make_valid()
        report = json.loads(self.audit().stdout)
        self.assertEqual(report["active_dependency_edges"], 1)
        self.assertFalse(report["runtime_proven"])

    def test_foreign_platform_marker_is_evaluated(self):
        self.capture_environment(windows=True)
        self.write_lock(wheel(self.wheelhouse, "relay-app", dep='relay-win>=1; sys_platform == "win32"'))
        self.do_bundle()
        self.do_verify()
        self.assertIn("missing required relay-win", self.audit(expect=1).stderr)

    def test_foreign_dependency_passes_when_present(self):
        self.capture_environment(windows=True)
        self.write_lock(wheel(self.wheelhouse, "relay-app", dep='relay-win>=1; sys_platform == "win32"'),
                        wheel(self.wheelhouse, "relay-win", tag="cp312-cp312-win_amd64"))
        self.do_bundle()
        self.assertEqual(json.loads(self.audit().stdout)["active_dependency_edges"], 1)

    def test_inactive_markers_do_not_require_a_pin(self):
        self.capture_environment(windows=True)
        self.write_lock(wheel(self.wheelhouse, "relay-app", dep='relay-linux; sys_platform == "linux"'))
        self.do_bundle()
        self.assertEqual(json.loads(self.audit().stdout)["active_dependency_edges"], 0)

    def test_dependency_constraint_and_extras(self):
        self.capture_environment()
        self.write_lock(wheel(self.wheelhouse, "relay-app", dep='relay-win>=2'),
                        wheel(self.wheelhouse, "relay-win"))
        self.do_bundle()
        self.assertIn("is not satisfied", self.audit(expect=1).stderr)
        other = self.base / "second"
        f = self.wheelhouse / "relay_app-1.0-py3-none-any.whl"
        f.unlink()
        self.write_lock(wheel(self.wheelhouse, "relay-app", dep='relay-win[feature]'),
                        wheel(self.wheelhouse, "relay-second"))
        self.do_bundle(output=other)
        self.bundle = other
        self.assertIn("requests extras", self.audit(expect=1).stderr)

    def test_foreign_or_incomplete_marker_document_is_refused(self):
        self.capture_environment(windows=True)
        self.make_valid()
        marker = json.loads(self.marker_path.read_text())
        original = dict(marker)
        marker["target_sha256"] = "0"*64
        self.marker_path.write_text(json.dumps(marker))
        self.assertIn("not captured", self.audit(expect=1).stderr)
        del original["environment"]["sys_platform"]
        self.marker_path.write_text(json.dumps(original))
        self.assertIn("Marker values requires exactly", self.audit(expect=1).stderr)


    def test_requires_python_is_checked_against_captured_interpreter(self):
        self.capture_environment()
        self.write_lock(wheel(self.wheelhouse, "relay-app", requires_python=">=99"))
        self.do_bundle()
        self.assertIn("Requires-Python >=99 excludes", self.audit(expect=1).stderr)
