import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import compatdb
from test_compatdb import matrix, record, wheel

CLI = Path(__file__).resolve().parents[1] / "compatdb.py"
NATIVE = "demo-1-cp313-cp313-win_amd64.whl"
UNIVERSAL = "demo-1-py3-none-any.whl"
MANYTAGS = "demo-1-py2.py3-none-any.whl"
OLD_SDIST = "demo-1.tar.gz"
NEW_SDIST = "demo-1.zip"


def sdist(filename):
    return wheel(filename, packagetype="sdist")


def check(*f, cfg=None, observed=None):
    snapshot = record(*f)
    if observed is not None:
        snapshot["observed_utc"] = observed
        snapshot.pop("snapshot_sha256")
        snapshot["snapshot_sha256"] = compatdb.normalized_digest(snapshot)
    return compatdb.check(cfg or matrix(["cp313-cp313-win_amd64","py3-none-any"]), [snapshot])


class DetailedDiff(unittest.TestCase):
    def test_same_status_artifact_changes(self):
        a = check(wheel(), wheel(UNIVERSAL), sdist(OLD_SDIST))
        b = check(wheel(UNIVERSAL, digests={"sha256":"b"*64}), sdist(NEW_SDIST))
        old_copy,new_copy = copy.deepcopy(a),copy.deepcopy(b)
        default = compatdb.diff(a,b)
        result = compatdb.diff(a,b,details=True)
        self.assertEqual(default, {"schema_version":1,"changes":[]})
        self.assertEqual(result["changes"], default["changes"])
        row, = result["details"]
        self.assertEqual((row["before"],row["after"]), ("matching-wheel","matching-wheel"))
        self.assertEqual(row["observation"], {"before":"observed","after":"observed"})
        self.assertEqual(row["artifacts"], {
            "matching_wheels": {"added": [], "no_longer_matching":[NATIVE], "changed":[
                {"filename":UNIVERSAL, "sha256":{"before":"a"*64,"after":"b"*64,
                                               "comparison":"changed"}}]},
            "source_distributions": {"added":[NEW_SDIST],"no_longer_matching":[OLD_SDIST]},
        })
        self.assertEqual((a,b),(old_copy,new_copy))

    def test_tags_and_order(self):
        a = check(wheel(MANYTAGS), wheel(UNIVERSAL), sdist(OLD_SDIST), sdist(NEW_SDIST),
                  cfg=matrix(["py2-none-any","py3-none-any"]))
        reordered = copy.deepcopy(a)
        reordered["cells"][0]["matching_wheels"].reverse()
        reordered["cells"][0]["source_distributions"].reverse()
        for w in reordered["cells"][0]["matching_wheels"]:
            w["tags"].reverse()
        reordered["cells"][0]["evidence"]["observed_utc"] = "2027-01-01T05:00:00+00:00"
        reordered["cells"][0]["evidence"]["snapshot_sha256"] = "b"*64
        self.assertEqual(compatdb.diff(a,reordered,details=True)["details"], [])
        b = check(wheel(MANYTAGS), wheel(UNIVERSAL), sdist(OLD_SDIST), sdist(NEW_SDIST),
                  cfg=matrix(["py3-none-any"]))
        w, = compatdb.diff(a,b,details=True)["details"][0]["artifacts"]["matching_wheels"]["changed"]
        self.assertEqual(w, {"filename":MANYTAGS, "tags":{
            "before":["py2-none-any","py3-none-any"], "after":["py3-none-any"],
            "comparison":"changed"}})

    def test_observations_do_not_assert_removal(self):
        complete = check(wheel())
        missing = compatdb.check(matrix(), [])
        no_cell = dict(complete,cells=[])
        legacy = copy.deepcopy(complete)
        del legacy["cells"][0]["source_distributions"]
        invalid = check(wheel(), wheel(UNIVERSAL, requires_python="invalid"))
        for other,expected in ((missing,"unobserved"),(no_cell,"absent"),
                               (legacy,"legacy-missing"),(invalid,"unobserved")):
            with self.subTest(expected=expected):
                row, = compatdb.diff(complete,other,details=True)["details"]
                self.assertEqual(row["observation"]["after"],expected)
                self.assertIsNone(row["artifacts"])
        good_empty = check()
        row, = compatdb.diff(complete,good_empty,details=True)["details"]
        self.assertEqual(row["artifacts"]["matching_wheels"]["no_longer_matching"],[NATIVE])
        backward, = compatdb.diff(good_empty,complete,details=True)["details"]
        self.assertEqual(backward["artifacts"]["matching_wheels"]["added"],[NATIVE])

    def test_legacy_per_wheel_evidence(self):
        a = check(wheel())
        b = copy.deepcopy(a)
        del b["cells"][0]["matching_wheels"][0]["sha256"]
        row, = compatdb.diff(a,b,details=True)["details"]
        wheel_change, = row["artifacts"]["matching_wheels"]["changed"]
        self.assertEqual(wheel_change["sha256"],{"before":"a"*64,"after":None,
                                                "comparison":"unobserved"})

    def test_impossible_recorded_tags_do_not_assert_inventory_changes(self):
        complete = check(wheel(), wheel(UNIVERSAL), sdist(OLD_SDIST))
        for tags in ([], ["py3-none-any"], ["cp313-cp313-win_amd64","py3-none-any"]):
            with self.subTest(tags=tags):
                candidate = check(wheel())
                candidate["cells"][0]["matching_wheels"][0]["tags"] = tags
                for left,right,side in ((complete,candidate,"after"),(candidate,complete,"before")):
                    row, = compatdb.diff(left,right,details=True)["details"]
                    self.assertEqual(row["observation"][side],"unobserved")
                    self.assertIsNone(row["artifacts"])
                    self.assertEqual(compatdb.diff(left,right),{"schema_version":1,"changes":[]})

    def test_recorded_canonical_compressed_tags_and_legacy_none(self):
        name = "DeMo-1.0-Py2.Py3-none-any.whl"
        a = check(wheel(name),cfg=matrix(["py2-none-any","py3-none-any"]))
        b = check(wheel(name),cfg=matrix(["py3-none-any"]))
        b["cells"][0]["pin"] = "DEMO==1.0"
        row, = compatdb.diff(a,b,details=True)["details"]
        self.assertEqual(row["observation"],{"before":"observed","after":"observed"})
        change, = row["artifacts"]["matching_wheels"]["changed"]
        self.assertEqual(change,{"filename":name,"tags":{
            "before":["py2-none-any","py3-none-any"],"after":["py3-none-any"],
            "comparison":"changed"}})
        for missing in (False,True):
            with self.subTest(missing=missing):
                legacy = copy.deepcopy(b)
                if missing:
                    del legacy["cells"][0]["matching_wheels"][0]["tags"]
                else:
                    legacy["cells"][0]["matching_wheels"][0]["tags"] = None
                row, = compatdb.diff(b,legacy,details=True)["details"]
                change, = row["artifacts"]["matching_wheels"]["changed"]
                self.assertEqual(change["tags"],{"before":["py3-none-any"],"after":None,
                                                 "comparison":"unobserved"})

    def test_duplicate_artifacts_and_canonical_cell_identity(self):
        a = check(wheel(),sdist(OLD_SDIST))
        for field,entry in (("matching_wheels",a["cells"][0]["matching_wheels"][0]),
                            ("source_distributions",OLD_SDIST),
                            ("source_distributions",NATIVE)):
            with self.subTest(field=field,entry=entry):
                bad = copy.deepcopy(a)
                bad["cells"][0][field].append(entry)
                with self.assertRaisesRegex(ValueError,"duplicate artifact"):
                    compatdb.diff(a,bad,details=True)
                self.assertEqual(compatdb.diff(a,bad)["changes"],[])
        a["cells"].append(dict(a["cells"][0],pin="DEMO==1.0"))
        with self.assertRaisesRegex(ValueError,"one pin per package"):
            compatdb.diff(a,a,details=True)

    def test_policy_and_detailed_row_sort(self):
        a = check(wheel())
        b = copy.deepcopy(a)
        b["cells"][0].update(pin="Demo==1.0",python="3.13")
        self.assertEqual(compatdb.diff(a,b,details=True)["details"],[])
        b["cells"][0].update(pin="demo==2",python="3.14",required=False)
        b["cells"][0]["evidence"]["source"] = "https://pypi.org/pypi/demo/2/json"
        settings = compatdb.diff(a,b,details=True)["details"][0]["policy"]
        self.assertEqual(settings, {"pin":{"before":"demo==1","after":"demo==2"},
                                    "python":{"before":"3.13.0","after":"3.14"},
                                    "required":{"before":True,"after":False}})
        b["cells"].append(dict(b["cells"][0],pin="alice==1",target="x64",evidence=None))
        self.assertEqual([r["package"] for r in compatdb.diff(a,b,details=True)["details"]],
                         ["alice","demo"])

    def test_same_snapshot_only_compatibility_inventory_changed(self):
        receipt = record(wheel(), wheel(UNIVERSAL))
        a = compatdb.check(matrix(["cp313-cp313-win_amd64","py3-none-any"]),[receipt])
        b = compatdb.check(matrix(["py3-none-any"]),[receipt])
        row, = compatdb.diff(a,b,details=True)["details"]
        self.assertEqual(row["recorded_receipt"],"same")
        self.assertEqual(row["target_tags"],"unreported")
        self.assertEqual(row["artifact_scope"],"compatible-candidates-only")
        self.assertEqual(row["artifacts"]["matching_wheels"]["no_longer_matching"],[NATIVE])
        self.assertEqual(row["policy"],{})

    def test_validate_four_receipt_metadata_fields(self):
        a = check(wheel())
        for field,bad in (("snapshot_sha256","not-a-digest"),
                          ("source","https://pypi.org/pypi/other/1/json"),
                          ("source",23),("input_kind",[]),
                          ("observed_utc",True),("observed_utc","2026-12-08T00:00:00")):
            with self.subTest(field=field,bad=bad):
                bad_report = copy.deepcopy(a)
                bad_report["cells"][0]["evidence"][field] = bad
                with self.assertRaises(ValueError):
                    compatdb.diff(a,bad_report,details=True)
                self.assertEqual(compatdb.diff(a,bad_report)["changes"],[])
        for field in a["cells"][0]["evidence"]:
            legacy = copy.deepcopy(a)
            del legacy["cells"][0]["evidence"][field]
            row, = compatdb.diff(a,legacy,details=True)["details"]
            self.assertEqual(row["observation"]["after"],"legacy-missing")
            self.assertEqual(row["recorded_receipt"],"unknown")
            self.assertIsNone(row["artifacts"])

    def test_incomplete_unknown_and_contradictory_reports(self):
        complete = check(wheel(),sdist(OLD_SDIST))
        placeholder = copy.deepcopy(complete)
        placeholder["cells"][0].update(evidence={"placeholder":False},matching_wheels=[])
        row, = compatdb.diff(complete,placeholder,details=True)["details"]
        self.assertEqual(row["observation"]["after"],"legacy-missing")
        self.assertIsNone(row["artifacts"])
        for overrides in (
            {"status":"not-a-check-status"},
            {"status":"matching-wheel","matching_wheels":[]},
            {"status":"source-only","matching_wheels":[],"source_distributions":[]},
            {"status":"source-only"},
            {"status":"no-compatible-artifact"},
            {"status":"unobserved"},
        ):
            with self.subTest(overrides=overrides):
                malformed = copy.deepcopy(complete)
                malformed["cells"][0].update(overrides)
                with self.assertRaises(ValueError):
                    compatdb.diff(complete,malformed,details=True)
        source_missing_wheel = check(sdist(OLD_SDIST))
        row, = compatdb.diff(complete,source_missing_wheel,details=True)["details"]
        self.assertEqual(row["artifacts"]["matching_wheels"]["no_longer_matching"],[NATIVE])

    def test_byte_exact_cli_golden(self):
        a = check(wheel())
        b = check()
        golden = (
            b'{\n  "schema_version": 1,\n  "changes": [\n    {\n'
            b'      "package": "demo",\n      "target": "win",\n'
            b'      "before": "matching-wheel",\n'
            b'      "after": "no-compatible-artifact"\n    }\n  ]\n}\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            prior,next_ = (Path(tmp) / name for name in ("before.json","after.json"))
            # Preserve real capture() -> check() output through the CLI boundary.
            prior.write_text(json.dumps(a),encoding="utf-8")
            next_.write_text(json.dumps(b),encoding="utf-8")
            cli = [sys.executable,str(CLI),"diff",str(prior),str(next_)]
            result = subprocess.run(cli,check=True,capture_output=True)
            self.assertEqual(result.stdout.replace(b"\r\n",b"\n"),golden)
            self.assertEqual(result.stderr,b"")
            detailed = json.loads(subprocess.run(cli+["--details"],check=True,
                                                 capture_output=True).stdout)
        self.assertEqual(detailed,compatdb.diff(a,b,details=True))

    def test_gate_and_detailed_observation_keep_distinct_evidence(self):
        candidate = sdist("demo-1.0.zip")
        candidate["requires_python"] = None
        malformed = sdist("different-1.zip")
        receipt = record(candidate, malformed)
        receipt["project_requires_python"] = ">=3.99"
        receipt["snapshot_sha256"] = compatdb.normalized_digest(
            {k:v for k,v in receipt.items() if k != "snapshot_sha256"})
        result = compatdb.check(matrix(), [receipt])
        cell, = result["cells"]
        self.assertEqual((cell["status"],cell["reasons"]),("source-only",{"metadata-invalid":1}))
        self.assertEqual(cell["source_distributions"],["demo-1.0.zip"])
        row, = compatdb.diff(result,check(),details=True)["details"]
        self.assertEqual(row["observation"]["before"],"unobserved")
        self.assertIsNone(row["artifacts"])

        historical = copy.deepcopy(result)
        historical["cells"][0].update(source_distributions=["different-1.zip"],reasons={})
        row, = compatdb.diff(historical,check(),details=True)["details"]
        self.assertEqual(row["observation"]["before"],"unobserved")
        self.assertIsNone(row["artifacts"])
