import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import compatdb as db

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def wheel(file="demo-1-cp313-cp313-win_amd64.whl", **kw):
    return {"filename": file, "packagetype": "bdist_wheel", "requires_python": ">=3.10",
            "digests": {"sha256": "a"*64}, "yanked": False, **kw}


def record(*files):
    payload = {"info": {"name": "demo", "version": "1", "requires_python": ">=3.10"},
               "urls": list(files)}
    return db.capture("demo", "1", raw=json.dumps(payload).encode(), observed="2026-12-08T00:00:00+00:00")


def matrix(tags=None, required=True):
    return {"schema_version": 1, "packages": [{"name": "demo", "version": "1"}],
            "targets": [{"id": "win", "python": "3.13.0",
                         "tags": tags or ["cp313-cp313-win_amd64"], "required": required}]}


class CompatibilityTests(unittest.TestCase):
    def check_one(self, snapshot, *, cfg=None, state, code):
        result = db.check(cfg or matrix(), [] if snapshot is None else [snapshot])
        self.assertEqual(result["exit_code"], code)
        cell, = result["cells"]
        self.assertEqual(cell["status"], state)
        return cell

    def test_exact_matching_pin(self):
        cell = self.check_one(record(wheel()), state="matching-wheel", code=0)
        self.assertEqual(cell["matching_wheels"][0]["tags"], ["cp313-cp313-win_amd64"])

    def test_required_miss(self):
        self.check_one(record(wheel("demo-1-cp313-cp313-win_arm64.whl")),
                       state="no-compatible-artifact", code=1)

    def test_optional_miss(self):
        self.check_one(record(), cfg=matrix(required=False), state="no-compatible-artifact", code=0)

    def test_missing_receipt(self):
        self.check_one(None, state="unobserved", code=2)

    def test_source_only(self):
        file = wheel("demo-1.tar.gz")
        file["packagetype"] = "sdist"
        cell = self.check_one(record(file), state="source-only", code=1)
        self.assertEqual(cell["source_distributions"], ["demo-1.tar.gz"])

    def test_source_filename_provenance_cli(self):
        def source(name, *, yanked=False):
            raw = wheel(name)
            raw.update(packagetype="sdist", yanked=yanked)
            return raw

        cases = [
            ("wrong-name", [source("unrelated-1.tar.gz")], "unobserved", 2, [], {"metadata-invalid": 1}),
            ("wrong-version", [source("demo-2.zip")], "unobserved", 2, [], {"metadata-invalid": 1}),
            ("legacy-extension", [source("demo-1.tar.bz2")], "unobserved", 2, [], {"metadata-invalid": 1}),
            ("equivalent-pin", [source("Demo-1.0.zip")], "source-only", 1, ["Demo-1.0.zip"], {}),
            ("yanked-wrong", [source("wrong-9.zip", yanked=True)], "no-compatible-artifact", 1, [], {"yanked": 1}),
            ("wheel-dominates", [wheel(), source("unrelated-1.tar.gz")], "matching-wheel", 0, [], {"metadata-invalid": 1}),
            ("valid-source-dominates", [source("demo-1.0.tar.gz"), source("demo.zip")], "source-only", 1,
             ["demo-1.0.tar.gz"], {"metadata-invalid": 1}),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            matrix_path, snapshot_path = Path(tmp)/"matrix.json", Path(tmp)/"snapshot.json"
            matrix_path.write_text(json.dumps(matrix()), encoding="utf-8")
            for name, files, status, code, sources, reasons in cases:
                with self.subTest(name=name):
                    snapshot = record(*files)
                    data = json.dumps(snapshot)
                    snapshot_path.write_text(data, encoding="utf-8")
                    result = subprocess.run([sys.executable, str(ROOT/"compatdb.py"), "check",
                                             "--matrix", str(matrix_path), "--snapshot", str(snapshot_path), "--format", "json"],
                                            capture_output=True, text=True)
                    self.assertEqual(result.returncode, code, result.stderr or result.stdout)
                    cell, = json.loads(result.stdout)["cells"]
                    self.assertEqual((cell["status"], cell["source_distributions"], cell["reasons"]),
                                     (status, sources, reasons))
                    self.assertEqual(cell["evidence"]["snapshot_sha256"], snapshot["snapshot_sha256"])
                    self.assertEqual(snapshot_path.read_text(encoding="utf-8"), data)

    def test_corrupt_metadata(self):
        file = wheel()
        file["requires_python"] = "not a specifier"
        self.check_one(record(file), state="unobserved", code=2)

    def test_requires_python_per_artifact(self):
        file = wheel()
        file["requires_python"] = ">=3.14"
        cell = self.check_one(record(file), state="no-compatible-artifact", code=1)
        self.assertEqual(cell["reasons"], {"requires-python": 1})

    def test_per_file_null_missing_raw_and_empty_do_not_inherit_project_value(self):
        cfg = matrix(["py3-none-any"])
        cfg["targets"][0]["python"] = "3.11"
        for state in ("null", "missing", "empty"):
            with self.subTest(state=state):
                f = wheel("demo-1-py3-none-any.whl")
                if state == "missing":
                    del f["requires_python"]
                else:
                    f["requires_python"] = None if state == "null" else ""
                raw = json.dumps({"info": {"name": "demo", "version": "1", "requires_python": ">=3.12"},
                                  "urls": [f]}).encode()
                receipt = db.capture("demo", "1", raw=raw, observed="2026-12-08T00:00:00+00:00")
                frozen = copy.deepcopy(receipt)
                cell = self.check_one(receipt, cfg=cfg, state="matching-wheel", code=0)
                self.assertEqual(cell["reasons"], {})
                self.assertEqual(receipt["project_requires_python"], ">=3.12")
                self.assertEqual(receipt["artifacts"][0]["requires_python"], "" if state == "empty" else None)
                self.assertEqual(receipt, frozen)

    def test_rehashed_bad_normalized_requires_python_is_unobserved(self):
        for value in (False, 0, [], {}, "not a specifier", None):
            with self.subTest(value=value):
                receipt = record(wheel())
                f = receipt["artifacts"][0]
                if value is None:
                    del f["requires_python"]
                else:
                    f["requires_python"] = value
                receipt["snapshot_sha256"] = db.normalized_digest(
                    {k: v for k, v in receipt.items() if k != "snapshot_sha256"})
                cell = self.check_one(receipt, state="unobserved", code=2)
                self.assertEqual(cell["reasons"], {"metadata-invalid": 1})

    def test_yanked_policy(self):
        file = wheel()
        file["yanked"] = True
        cell = self.check_one(record(file), state="no-compatible-artifact", code=1)
        self.assertEqual(cell["reasons"], {"yanked": 1})

    def test_explicit_abi3_and_pure_python(self):
        cfg = matrix(["cp312-abi3-win_amd64", "py3-none-any"])
        files = [wheel("demo-1-cp312-abi3-win_amd64.whl"), wheel("demo-1-py3-none-any.whl")]
        cell = self.check_one(record(*files), cfg=cfg, state="matching-wheel", code=0)
        self.assertEqual(len(cell["matching_wheels"]), 2)

    def test_wrong_pin(self):
        self.check_one(record(wheel("demo-2-cp313-cp313-win_amd64.whl")), state="unobserved", code=2)

    def test_receipts_tamper_and_duplicate(self):
        s = record(wheel())
        bad = copy.deepcopy(s)
        bad["artifacts"][0]["yanked"] = True
        with self.assertRaisesRegex(ValueError, "digest"):
            db.check(matrix(), [bad])
        with self.assertRaisesRegex(ValueError, "one snapshot"):
            db.check(matrix(), [s, s])

    def test_equivalent_release_spellings_match_and_preserve_receipt(self):
        payload = {
            "info": {"name": "Demo_Pkg", "version": "1.0.0", "requires_python": ">=3.10"},
            "urls": [wheel("demo_pkg-1.0.0-cp313-cp313-win_amd64.whl")],
        }
        raw = json.dumps(payload).encode()
        observed = "2026-12-08T00:00:00+00:00"
        canonical = db.capture("Demo-Pkg", "1.0.0", raw=raw, observed=observed)
        before = copy.deepcopy(canonical)
        requested = db.capture("demo.pkg", "1.0", raw=raw, observed=observed)
        self.assertEqual(requested["pin"], "demo-pkg==1.0")
        self.assertEqual(requested["source"], "https://pypi.org/pypi/demo-pkg/1.0/json")
        self.assertNotEqual(requested["snapshot_sha256"], canonical["snapshot_sha256"])
        cfg = matrix()
        cfg["packages"] = [{"name": "demo-pkg", "version": "1.0"}]
        cell = self.check_one(canonical, cfg=cfg, state="matching-wheel", code=0)
        self.assertEqual(cell["pin"], "demo-pkg==1.0")
        self.assertEqual(cell["evidence"]["snapshot_sha256"], canonical["snapshot_sha256"])
        self.assertEqual(canonical, before)
        with self.assertRaisesRegex(ValueError, "one snapshot"):
            db.check(cfg, [canonical, requested])
        cfg["packages"].append({"name": "Demo_Pkg", "version": "1.0.0"})
        with self.assertRaisesRegex(ValueError, "unique packages"):
            db.check(cfg, [canonical])

    def test_non_equivalent_pypi_release_is_still_rejected(self):
        raw = json.dumps({"info": {"name": "demo", "version": "1.0.1"}, "urls": []}).encode()
        with self.assertRaisesRegex(ValueError, "does not match"):
            db.capture("demo", "1.0", raw=raw)

    def test_diff(self):
        a = db.check(matrix(), [record(wheel())])
        b = db.check(matrix(), [record()])
        self.assertEqual(db.diff(a, a)["changes"], [])
        self.assertEqual(db.diff(a, b)["changes"][0]["after"], "no-compatible-artifact")

    def test_safe_write_never_replaces(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)/"example.txt"
            db.safe_write(p, "initial")
            with self.assertRaises(FileExistsError):
                db.safe_write(p, "replacement")
            self.assertEqual(p.read_text(), "initial")

    def test_real_pyarrow_receipt_and_cli(self):
        matrix_file = EXAMPLES/"pyarrow-matrix.json"
        snapshot_file = EXAMPLES/"pyarrow-22.0.0.snapshot.json"
        receipt = db.read(snapshot_file)
        self.assertEqual(len([f for f in receipt["artifacts"] if f["kind"]=="bdist_wheel"]), 49)
        result = db.check(db.read(matrix_file), [receipt])
        self.assertEqual({c["target"]:c["status"] for c in result["cells"]}, {
            "linux-x86_64":"matching-wheel", "linux-riscv64":"source-only",
            "windows-amd64":"matching-wheel", "windows-arm64":"source-only"})
        args = ["--matrix", str(matrix_file), "--snapshot", str(snapshot_file)]
        cli = [sys.executable, str(ROOT/"compatdb.py")]
        csv_run = subprocess.run(cli+["check"]+args+["--format","csv"], capture_output=True,text=True,check=True)
        self.assertIn("wheel_count", csv_run.stdout)
        explain = subprocess.run(cli+["explain"]+args+["--target","windows-arm64","--package","pyarrow"],
                                 capture_output=True,text=True,check=True)
        self.assertEqual(json.loads(explain.stdout)["cells"][0]["status"], "source-only")


if __name__ == "__main__":
    unittest.main()
