import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from fixture import git, make

CLI=Path(__file__).resolve().with_name("checkout_lens.py")

class CheckoutLens(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo=Path(self.temp.name)/"objects.git"

    def run_lens(self, *opts):
        return subprocess.run([sys.executable,str(CLI),"--repo",str(self.repo),"--format","json",*opts],
                              capture_output=True,text=True,encoding="utf-8")

    def case(self, paths, *opts):
        make(self.repo, {"tip":paths})
        p=self.run_lens("--ref","tip",*opts)
        return p, json.loads(p.stdout)

    def test_clean_bare_repo(self):
        p,o=self.case(["Docs/readme.txt","Docs/sub/learn.md","root.md"])
        self.assertEqual(p.returncode, 0)
        self.assertEqual(o["new"], [])

    def test_ascii_case_collision(self):
        p,o=self.case(["README.md","Readme.md"])
        self.assertEqual(p.returncode, 1)
        self.assertEqual({f["profile"] for f in o["new"]}, {"windows","mac-default"})

    def test_file_directory_collision(self):
        _,o=self.case(["Guide","guide/topic.txt"])
        self.assertEqual({f["rule"] for f in o["new"]}, {"file-directory-collision"})

    def test_symlink_directory_collision(self):
        self.repo.mkdir()
        git(self.repo,"init","--bare","-q")
        link=git(self.repo,"hash-object","-w","--stdin",data=b"synthetic-target").strip()
        blob=git(self.repo,"hash-object","-w","--stdin",data=b"fixture bytes\n").strip()
        child=git(self.repo,"mktree","-z",data=b"100644 blob "+blob+b"\tx\0").strip()
        tree=git(self.repo,"mktree","-z",data=b"120000 blob "+link+b"\tLib\0"
                 +b"040000 tree "+child+b"\tlib\0").strip()
        commit=git(self.repo,"-c","user.name=Fixture","-c","user.email=fixture@example.invalid",
                   "commit-tree",tree.decode(),data=b"fixture\n").strip().decode()
        git(self.repo,"update-ref","refs/heads/tip",commit)
        listing=git(self.repo,"ls-tree","-z","tip")
        self.assertIn(b"120000 blob "+link+b"\tLib\0",listing)
        self.assertIn(b"040000 tree "+child+b"\tlib\0",listing)
        before=git(self.repo,"show-ref")
        p=self.run_lens("--ref","tip")
        self.assertEqual(p.returncode,1,p.stderr)
        findings=json.loads(p.stdout)["new"]
        self.assertCountEqual(
            [(f["profile"],f["rule"],f["paths"]) for f in findings],
            [("windows","file-directory-collision",["Lib","lib"]),
             ("mac-default","file-directory-collision",["Lib","lib"])])
        self.assertEqual(git(self.repo,"show-ref"),before)
        self.assertEqual(git(self.repo,"ls-tree","-z","tip"),listing)
        self.assertFalse((self.repo/"index").exists())

    def test_distinct_files_in_two_aliased_directories(self):
        _,o=self.case(["DOCS/a","Docs/b"])
        self.assertEqual([f["paths"] for f in o["new"]], [["DOCS","Docs"]]*2)

    def test_mac_normalization_single_profile(self):
        p,o=self.case(["Café.txt","Cafe\u0301.txt"], "--profile","mac-default")
        self.assertEqual(p.returncode, 1)
        self.assertEqual(len(o["new"]),1)
        self.assertEqual(o["new"][0]["rule"],"alias-collision")

    def test_windows_filename_rules(self):
        _,o=self.case(["folder/AUX.txt","COM².txt","a?b","with-period.","ok"],
                      "--profile","windows")
        finding={(f["rule"],f["paths"][0]) for f in o["new"]}
        self.assertEqual(finding, {("windows-device-name","folder/AUX.txt"),
                         ("windows-device-name","COM².txt"),("windows-invalid-character","a?b"),
                         ("windows-trailing-dot-or-space","with-period.")})

    def test_new_existing_and_resolved(self):
        make(self.repo, {"base":["Old","old","P","p"],
                         "tip":["Old","old","Q","q"]})
        p=self.run_lens("--base","base","--ref","tip","--profile","windows")
        o=json.loads(p.stdout)
        self.assertEqual(p.returncode,1)
        self.assertEqual([o[k][0]["paths"] for k in ("new","existing","resolved")],
                         [["Q","q"],["Old","old"],["P","p"]])

    def test_existing_findings_do_not_fail_new_gate(self):
        make(self.repo, {"base":["D","d"],"tip":["D","d","new"]})
        p=self.run_lens("--base","base","--ref","tip")
        self.assertEqual(p.returncode,0)
        self.assertEqual(len(json.loads(p.stdout)["existing"]),2)

    def test_tab_and_newline_not_split(self):
        _,o=self.case(["line\nname","tab\tname"],"--profile","windows")
        self.assertEqual(sorted(f["paths"][0] for f in o["new"]),["line\nname","tab\tname"])

    def test_nonutf8_is_flagged(self):
        _,o=self.case(["byte-\udcff"])
        self.assertEqual({f["rule"] for f in o["new"]},{"not-utf8"})

    def test_bad_ref_does_not_report_clean(self):
        make(self.repo, {"tip":["file"]})
        p=self.run_lens("--ref","--help-no-such-object")
        self.assertEqual(p.returncode,2)
        self.assertEqual(p.stdout,"")

    def test_works_in_current_directory_without_changing_index(self):
        make(self.repo, {"tip":["Base","base"]})
        before=git(self.repo,"show-ref")
        p=self.run_lens("--ref","tip")
        self.assertEqual(p.returncode,1)
        self.assertFalse((self.repo/"index").exists())
        self.assertEqual(git(self.repo,"show-ref"),before)
