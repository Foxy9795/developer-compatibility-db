"""Compare checkout-lens to Git and pinned pre-commit-hooks in Linux scratch repos."""
import argparse
import json
import re
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
from fixture import git, make

HERE=Path(__file__).resolve().parent

def execute(cmd, cwd, repeats=1):
    ms=[]
    out=None
    for _ in range(repeats):
        then=time.perf_counter()
        out=subprocess.run(cmd,cwd=cwd,capture_output=True,text=True,encoding="utf-8",errors="replace")
        ms.append(round((time.perf_counter()-then)*1000,3))
    return {"exit":out.returncode, "stdout":out.stdout.strip(), "stderr":out.stderr.strip(),
            "median_ms":round(statistics.median(ms),3)}

def compare(hook_python, windows_manifest, root):
    # This upstream hook uses language: fail with a files regex as its entire decision.
    source=windows_manifest.read_text(encoding="utf-8")
    window_section=source.split("id: check-illegal-windows-names",1)[1].split("-   id:",1)[0]
    if "language: fail" not in window_section:
        raise RuntimeError("Windows hook definition changed")
    condition=re.search(r"^    files: '(.*)'$",window_section,re.M)
    if condition is None:
        raise RuntimeError("unrecognized Windows hook regex")
    windows_filter=re.compile(condition[1])

    out={}
    cases={
        "ascii":["ReadMe.txt","readme.txt"],
        "unicode":["Café.txt","Cafe\u0301.txt"],
        "windows_device":["base.txt","NUL.txt"],
        "matrix_clean_1800":[f"Docs/group-{i//45:03}/page-{i:04}.txt" for i in range(1800)],
    }
    for name, paths in cases.items():
        bare=root/(name+".git")
        work=root/(name+"-work")
        make(bare,{"tip":paths})
        material=execute(["git","-C",str(bare),"worktree","add","--detach",str(work),"tip"],root)
        if material["exit"]!=0:
            raise RuntimeError("fixture checkout failed: "+material["stderr"])
        git(work,"config","core.quotepath","false")
        repeats=5 if name.startswith("matrix") else 1
        windows_flagged=[p for p in paths if windows_filter.search(p)]
        out[name]={
            "file_count":len(paths),
            "lens_bare": execute([sys.executable,str(HERE/"checkout_lens.py"),"--repo",str(bare),"--ref","tip"],
                                 root,repeats),
            "git_fsck_strict": execute(["git","-C",str(bare),"fsck","--strict","--no-reflogs","tip"],root,repeats),
            "hooks_case_worktree":execute([hook_python,"-m","pre_commit_hooks.check_case_conflict",*paths],work,repeats),
            "windows_hook_exact_upstream_filter":{"exit":int(bool(windows_flagged)), "paths":windows_flagged}
        }
        for cmd in ("hooks_case_worktree",):
            if "No module named" in out[name][cmd]["stderr"]:
                raise RuntimeError(out[name][cmd]["stderr"])
    return out

if __name__=="__main__":
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--hook-python",required=True,help="python executable with pinned pre-commit-hooks installed")
    a.add_argument("--windows-hook-manifest", type=Path, required=True, help="path to pinned upstream .pre-commit-hooks.yaml")
    args=a.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(compare(str(Path(args.hook_python).absolute()),args.windows_hook_manifest,Path(tmp)),indent=2,ensure_ascii=True))
