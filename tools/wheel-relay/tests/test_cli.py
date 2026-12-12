import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from examples.make_demo import wheel

ROOT = Path(__file__).resolve().parents[1]

def cmd(*args, expect=0):
    p = subprocess.run([sys.executable, "-m", "wheel_relay", *map(str,args)], cwd=ROOT,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=60)
    if p.returncode != expect:
        raise AssertionError((args, p.returncode, p.stdout, p.stderr))
    return p

class WheelRelayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="relay-test-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.wheelhouse = self.base / "wheelhouse"
        self.wheelhouse.mkdir()
        self.target = self.base / "target.json"
        self.lock = self.base / "trusted.json"
        self.bundle = self.base / "bundle with spaces"
        cmd("target","--output",self.target)

    def write_lock(self,*pins):
        self.lock.write_text(json.dumps({"schema": 1, "packages": pins}))

    def write_target(self, change):
        obj = json.loads(self.target.read_text())
        obj.update(change)
        self.target.write_text(json.dumps(obj))

    def do_bundle(self, expect=0, output=None):
        return cmd("bundle","--wheelhouse",self.wheelhouse,"--lock",self.lock,
                   "--target",self.target,"--output",output or self.bundle,expect=expect)

    def do_verify(self, expect=0):
        return cmd("verify","--bundle",self.bundle,"--trusted-lock",self.lock,expect=expect)

    def make_valid(self):
        self.write_lock(wheel(self.wheelhouse,"relay-alpha"),wheel(self.wheelhouse,"relay-beta",dep="relay-alpha==1.0"))
        self.do_bundle()

    def test_relocated_and_deterministic(self):
        self.make_valid()
        other = self.base / "same content"
        self.do_bundle(output=other)
        self.assertEqual((self.bundle/"manifest.json").read_bytes(),(other/"manifest.json").read_bytes())
        self.bundle.rename(self.base/"entirely relocated")
        self.bundle=self.base/"entirely relocated"
        p=self.do_verify()
        self.assertIn("matched independent lock",p.stdout)

    def test_build_tag_tie_break_preserves_target_and_hash_priorities(self):
        generic = "py3-none-any"
        preferred = "cp312-none-any"
        self.write_target({"tags": [preferred, generic]})
        cases = (
            ("numeric", [(2, generic), (9, generic), (10, generic)], (0, 1, 2), 2),
            ("numeric descending", [(2, generic), (9, generic)], (0, 1), 1),
            ("suffix", [("2a", generic), ("2b", generic)], (0, 1), 1),
            ("target first", [(99, generic), (2, preferred)], (0, 1), 1),
            ("absent tag below numeric", [(None, generic), (0, generic)], (0, 1), 1),
            ("absent tag alone", [(None, generic)], (0,), 0),
            ("only approved builds", [(2, generic), (9, generic), (10, generic)], (0, 1), 1),
            ("unapproved high build skipped", [(2, generic), (10, generic)], (0,), 0),
        )
        for index, (label, builds, approved, wanted) in enumerate(cases):
            with self.subTest(case=label):
                for artifact in self.wheelhouse.iterdir():
                    artifact.unlink()
                pins = [
                    wheel(self.wheelhouse, "relay-build", tag=tag, build=build,
                          body=f"BUILD = {build!r}\n")
                    for build, tag in builds
                ]
                locked = pins[0] | {"sha256": [pins[i]["sha256"][0] for i in approved]}
                self.write_lock(locked)
                output = self.base / f"build-case-{index}"
                self.do_bundle(output=output)
                entry, = json.loads((output / "manifest.json").read_text())["entries"]
                build, tag = builds[wanted]
                build_part = f"{build}-" if build is not None else ""
                self.assertEqual(entry["file"], f"relay_build-1.0-{build_part}{tag}.whl")
                self.assertEqual(entry["sha256"], pins[wanted]["sha256"][0])

    def test_internal_only_is_not_trusted(self):
        self.make_valid()
        p=cmd("verify","--bundle",self.bundle)
        self.assertIn("internal consistency only",p.stdout)

    def test_verify_json_bindings_and_transfer_only_scope(self):
        self.make_valid()
        args = ("verify", "--bundle", self.bundle, "--json")
        expected = {"schema": 1, "status": "pass", "scope": "bundle-verification", "wheels": 2,
                    "manifest_sha256": hashlib.sha256((self.bundle / "manifest.json").read_bytes()).hexdigest(),
                    "target_sha256": hashlib.sha256((self.bundle / "target.json").read_bytes()).hexdigest(),
                    "matched_trusted_lock": False, "matched_trusted_target": False, "runtime_proven": False}
        for check_lock in (False, True):
            for check_target in (False, True):
                optional = (("--trusted-lock", self.lock) if check_lock else ()) + (
                    ("--trusted-target", self.target) if check_target else ())
                p = cmd(*args, *optional)
                self.assertFalse(p.stderr)
                self.assertEqual(json.loads(p.stdout), expected | {
                    "matched_trusted_lock": check_lock, "matched_trusted_target": check_target})
        self.assertEqual(self.do_verify().stdout,
                         "PASS: 2 wheels; matched independent lock. Runtime install not yet proven.\n")

    def test_verify_json_failure_has_no_receipt(self):
        self.make_valid()
        args = ("verify", "--bundle", self.bundle, "--json")
        lock = json.loads(self.lock.read_text())
        self.write_lock(lock["packages"][0])
        p = cmd(*args, "--trusted-lock", self.lock, expect=1)
        self.assertEqual(p.stdout, "")
        self.assertIn("independent trusted lock", p.stderr)
        self.write_target({"platform": "different-platform"})
        p = cmd(*args, "--trusted-target", self.target, expect=1)
        self.assertEqual(p.stdout, "")
        self.assertIn("independent trusted target", p.stderr)
        path = next((self.bundle / "wheels").iterdir())
        original = path.read_bytes()
        path.write_bytes(bytes([original[0] ^ 1]) + original[1:])
        p = cmd(*args, expect=1)
        self.assertEqual(p.stdout, "")
        self.assertIn("SHA-256 mismatch", p.stderr)

    def test_no_overwrite_input_or_bundle(self):
        self.make_valid()
        original=(self.bundle/"manifest.json").read_bytes()
        self.assertIn("already exists",self.do_bundle(expect=1).stderr)
        self.assertEqual((self.bundle/"manifest.json").read_bytes(),original)
        self.assertIn("exists",cmd("target","--output",self.target,expect=1).stderr)

    def test_missing_wheel_identifies_package(self):
        self.make_valid()
        (self.bundle/"wheels/relay_alpha-1.0-py3-none-any.whl").unlink()
        p=self.do_verify(expect=1)
        self.assertIn("Missing wheel: relay_alpha",p.stderr)
        self.assertIn("relay-alpha==1.0",p.stderr)

    def test_tampered_wheel_stops_install(self):
        self.make_valid()
        f=self.bundle/"wheels/relay_alpha-1.0-py3-none-any.whl"
        x=bytearray(f.read_bytes())
        x[45] ^= 1
        f.write_bytes(x)
        p=self.do_verify(expect=1)
        self.assertIn("SHA-256 mismatch",p.stderr)

    def test_wrong_platform_wheel_not_guessed(self):
        self.write_lock(wheel(self.wheelhouse,"relay-foreign",tag="cp38-cp38-win_amd64"))
        self.assertIn("no target-compatible wheel",self.do_bundle(expect=1).stderr)
        self.assertFalse(self.bundle.exists())

    def test_hash_from_wrong_target_not_accepted(self):
        pin=wheel(self.wheelhouse,"relay-alpha")
        pin["sha256"]=["0"*64]
        self.write_lock(pin)
        self.assertIn("hash is not in the trusted lock",self.do_bundle(expect=1).stderr)

    def test_manifest_replaced_with_other_valid_bundle_detected(self):
        self.make_valid()
        self.write_lock(wheel(self.wheelhouse,"relay-other"))
        self.assertIn("independent trusted lock",self.do_verify(expect=1).stderr)

    def test_extra_artifacts_refused(self):
        self.make_valid()
        (self.bundle/"wheels/unknown.whl").touch()
        self.assertIn("Untracked files",self.do_verify(expect=1).stderr)

    def test_archive_path_traversal_rejected_before_install(self):
        self.write_lock(wheel(self.wheelhouse,"relay-path",unsafe="../outside.txt"))
        self.assertIn("unsafe archive entry",self.do_bundle(expect=1).stderr)
        self.assertFalse((self.base/"outside.txt").exists())

    def test_metadata_url_dependency_disallowed(self):
        self.write_lock(wheel(self.wheelhouse,"relay-url",dep="relay-alpha @ https://example.invalid/pkg.whl"))
        self.assertIn("direct URL dependencies",self.do_bundle(expect=1).stderr)

    def test_duplicate_normalized_lock_names_rejected(self):
        p=wheel(self.wheelhouse,"relay-alpha")
        self.write_lock(p,p|{"name":"RELAY_alpha"})
        self.assertIn("Duplicate normalized package name",self.do_bundle(expect=1).stderr)

    def test_strict_hashed_requirements_supported_and_urls_rejected(self):
        r=self.base/"reqs.txt"
        r.write_text("# generated elsewhere\nrelay-alpha==1.0 \\\n  --hash=sha256:" + "d"*64 + "\n")
        result=cmd("lock","--requirements",r)
        self.assertEqual(json.loads(result.stdout)["packages"][0]["sha256"],["d"*64])
        r.write_text("relay-alpha @ https://example.invalid/file.whl\n")
        self.assertIn("require NAME==VERSION",cmd("lock","--requirements",r,expect=1).stderr)

    def test_target_runtime_mismatch_before_install(self):
        self.write_target({"platform":"other-platform"})
        self.write_lock(wheel(self.wheelhouse,"relay-alpha"))
        self.do_bundle()
        p=cmd("prove","--bundle",self.bundle,"--trusted-lock",self.lock,expect=1)
        self.assertIn("Target mismatch for platform",p.stderr)

    def test_netns_prove_relocated_bundle_and_imports(self):
        if not sys.platform.startswith("linux") or not shutil.which("unshare"):
            self.skipTest("Linux unshare unavailable")
        if subprocess.run(["unshare","-Urn","--","true"],capture_output=True).returncode:
            self.skipTest("network namespaces disabled by host")
        self.make_valid()
        self.bundle.rename(self.base/"moved")
        self.bundle=self.base/"moved"
        p=cmd("prove","--bundle",self.bundle,"--trusted-lock",self.lock,
              "--smoke-import","relay_alpha","--smoke-import","relay_beta")
        r=json.loads(p.stdout)
        self.assertTrue(r["network_isolated"])
        self.assertEqual(r["pip_check"],"pass")
        self.assertEqual(r["packages"],{"relay-alpha":"1.0","relay-beta":"1.0"})

    def test_pipe_mode_never_claims_network_isolation(self):
        self.make_valid()
        d=self.base/"my venv"
        receipt=self.base/"receipt.json"
        cmd("install","--bundle",self.bundle,"--trusted-lock",self.lock,"--venv",d,
            "--isolation","pip","--receipt",receipt,"--smoke-import","relay_beta")
        self.assertFalse(json.loads(receipt.read_text())["network_isolated"])
        self.assertTrue((d/"pyvenv.cfg").is_file())

    def test_prove_and_install_refuse_invalid_requires_python_before_venv(self):
        cases = (
            ("malformed", ">=3.14.*", "invalid Requires-Python"),
            ("duplicate", ">=3.11\nRequires-Python: >=3.11", "multiple Requires-Python fields"),
        )
        for label, field, message in cases:
            with self.subTest(case=label):
                name = f"relay-python-{label}"
                self.write_lock(wheel(self.wheelhouse, name, requires_python=field))
                bundle = self.base / f"bundle-{label}"
                self.do_bundle(output=bundle)
                cmd("verify", "--bundle", bundle, "--trusted-lock", self.lock)
                venv = self.base / f"venv-{label}"
                for command, options in (("prove", ()), ("install", ("--venv", venv))):
                    receipt = self.base / f"{command}-{label}.json"
                    p = cmd(command, "--bundle", bundle, "--trusted-lock", self.lock,
                            "--isolation", "pip", "--receipt", receipt, *options, expect=1)
                    self.assertIn(name.replace("-", "_") + "-1.0-py3-none-any.whl", p.stderr)
                    self.assertIn(message, p.stderr)
                    self.assertFalse(receipt.exists())
                    self.assertFalse(venv.exists())

    def test_prove_allows_valid_or_empty_requires_python(self):
        self.write_lock(
            wheel(self.wheelhouse, "relay-python-valid", requires_python=">=3.11") | {"version": "1.0.0"},
            wheel(self.wheelhouse, "relay-python-empty", requires_python=" "),
            wheel(self.wheelhouse, "relay-python-absent"),
        )
        self.do_bundle()
        p = cmd("prove", "--bundle", self.bundle, "--trusted-lock", self.lock, "--isolation", "pip")
        proof = json.loads(p.stdout)
        self.assertEqual(proof["result"], "pass")
        self.assertEqual(proof["packages"], {
            "relay-python-valid": "1.0", "relay-python-empty": "1.0", "relay-python-absent": "1.0",
        })

    def test_pip_fails_missing_transitive_pin_even_if_bundle_is_consistent(self):
        self.write_lock(wheel(self.wheelhouse,"relay-beta",dep="relay-alpha==1.0"))
        self.do_bundle()
        self.do_verify()
        p=cmd("prove","--bundle",self.bundle,"--trusted-lock",self.lock,
              "--isolation","pip",expect=1)
        self.assertIn("relay-alpha",p.stderr)
        self.assertNotIn('"result": "pass"',p.stdout)

if __name__ == "__main__":
    unittest.main()
