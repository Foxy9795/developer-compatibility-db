# Pilot: verify an offline pyappdist pandascli wheel bundle on Linux

This walkthrough uses the public [pyappdist pandascli sample](https://github.com/atsuoishimoto/pyappdist/tree/5ad3cd720d12dec07fb3ba31940e516d1c12e441/samples/pandascli) and the published [Wheel Relay 0.3.0 wheel](https://github.com/Foxy9795/developer-compatibility-db/releases/tag/wheel-relay-v0.3.0). It checks one Linux x86-64 CPython 3.12 deployment target; it does not build a pyappdist distribution or install a Windows package.

## What this catches

| Bundle | Structural verification | Dependency or compatibility result |
| --- | --- | --- |
| Four compatible wheels pinned in the sample's lock | Pass | Base dependency audit passes: four wheels, three active edges. |
| Same pins except NumPy omitted before creating the bundle | Pass | Exit 1: pandas requires NumPy on this target. |
| Compatible NumPy replaced with its same-version Windows wheel | Bundle not created | Exit 1: no target-compatible NumPy wheel. |

The omission models a preparation or transfer selection mistake, not a defect in pyappdist. Removing a wheel listed in the manifest *after* bundle creation is a different case: structural verification checks that the listed wheel is present and matches its pinned hash. This pilot converts selected runtime pins to Wheel Relay's small JSON lock for `check-deps`; it is **not** an example of feeding the raw uv lock to `check-pylock` or a claim of PEP 751 interoperability.

## Reproduce on a representative target

Requirements: Linux x86-64 with glibc 2.27 or newer for these pinned wheels, CPython 3.12 with `venv` and pip, Git, curl, and GNU coreutils. Initial acquisition needs network access to GitHub and PyPI. Use a new working directory; do not point the script at an existing bundle or environment. Review the code and the separately pinned official artifacts before running them. A kernel-isolated proof additionally requires a working `unshare -Urn`. Otherwise this demonstration explicitly logs that it is using pip's no-index mode, which is not network isolation. The run reported here used a network namespace, not the fallback.

The script checks the source and uv lock against their Git blob IDs at the pinned commit. It verifies each downloaded wheel's SHA-256 against both that lock and the matching PyPI release metadata. The four runtime wheels are pandas 3.0.3, NumPy 2.4.6, python-dateutil 2.9.0.post0 and six 1.17.0. Packaging is used by the checker; tzdata is checked but not bundled on this target. The Windows NumPy wheel serves as a negative control and is never installed. The pilot discards inherited pip settings and disables pip configuration files before using new virtual environments.

```sh
set -eu
work="$(mktemp -d)"
cd "$work"
cat > pilot.py <<'PY'
if not __debug__:
    raise SystemExit("Run this pilot without Python optimization so integrity checks stay enabled.")

import concurrent.futures
import hashlib,json,os,platform,shutil,subprocess,sys,tomllib,urllib.parse,zipfile,email
from pathlib import Path
# The isolated launcher protects this interpreter; also clean subprocess Python environments.
for name in tuple(os.environ):
 if name.upper().startswith("PIP_") or name.upper() in {"PYTHONOPTIMIZE","PYTHONPATH","PYTHONHOME","PYTHONSTARTUP","PYTHONUSERBASE"}:
  del os.environ[name]
# Ignore user/global pip config. Installs below always name a fresh venv's interpreter.
os.environ["PIP_CONFIG_FILE"]=os.devnull
p=Path.cwd(); wheelhouse=p/"wheels"; wheelhouse.mkdir()
def run(args,rc=0):
 x=subprocess.run(list(map(str,args)),capture_output=True,text=True)
 if x.returncode!=rc: raise AssertionError((args,x.returncode,x.stdout,x.stderr))
 print("RESULT",args[0],args[1:3],x.returncode,x.stdout[-2000:],x.stderr[-2000:],flush=True);return x
def fetch(url,dst):
 u=urllib.parse.urlsplit(url)
 if u.scheme != "https" or u.netloc not in {"github.com","raw.githubusercontent.com","pypi.org","files.pythonhosted.org"}:
  raise ValueError("Unexpected download host or protocol")
 subprocess.run(["curl","-q","--proto","=https","--proto-redir","=https","-fsSL","--connect-timeout","8","--retry","2","--max-time","60",url,"-o",str(dst)],check=True)
def hexsha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
assert sys.version_info[:2]==(3,12) and sys.platform=="linux" and platform.machine()=="x86_64"
for name,path,sha in [["sample.py","samples/pandascli/src/pandascli/__init__.py","facfde4bafd7da853035f0bce081137dbdf300c8"],["uv.lock","samples/pandascli/uv.lock","6f84aaa3941a4d8a5fcd5e784836a2579c99284d"]]:
 f=p/name
 fetch("https://raw.githubusercontent.com/atsuoishimoto/pyappdist/5ad3cd720d12dec07fb3ba31940e516d1c12e441/"+path,f)
 assert subprocess.check_output(["git","hash-object",str(f)],text=True).strip()==sha
lock=tomllib.loads((p/"uv.lock").read_text())
from importlib import metadata
matrix={}
requests=[("numpy","cp312-cp312-manylinux_2_27_x86_64"),("numpy","cp312-cp312-win_amd64"),("pandas","cp312-cp312-manylinux_2_24_x86_64"),("python-dateutil","-none-any"),("six","-none-any"),("tzdata","-none-any"),("packaging","-none-any")]
def worker(task):
 name,hint=task
 pkg=next(v for v in lock["package"] if v["name"]==name)
 match=[w for w in pkg["wheels"] if hint in w["url"] and "musllinux" not in w["url"]]
 assert len(match)==1,(name,hint,match)
 w=match[0]; fname=w["url"].rsplit("/",1)[-1]; dest=wheelhouse/fname; sha=w["hash"].split(":",1)[-1]
 meta=p/(fname+"-pypi.json")
 if not meta.exists(): fetch("https://pypi.org/pypi/"+name+"/"+pkg["version"]+"/json",meta)
 item=next(v for v in json.loads(meta.read_text())["urls"] if v["filename"]==fname)
 assert item["digests"]["sha256"]==sha and item["url"]==w["url"] and not item["yanked"]
 fetch(w["url"],dest); assert hexsha(dest)==sha and dest.stat().st_size==w["size"]
 matrix[(name,"win" if "win_amd64" in hint else "main")]=(dest,{"name":name,"version":pkg["version"],"sha256":[sha]})
 print("PIN",name,fname,sha,flush=True)
with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
 list(ex.map(worker,requests))
relay=p/"wheel_relay-0.3.0-py3-none-any.whl"
fetch("https://github.com/Foxy9795/developer-compatibility-db/releases/download/wheel-relay-v0.3.0/"+relay.name,relay)
assert hexsha(relay)=="5bf2505b0eda44ee0da55d22a0ceb14db0a39d0322a7bcd5e12fccb2a38d1248"
run([sys.executable,"-m","venv",p/"checker"])
exe=p/"checker/bin/python"
run([exe,"-m","pip","install","--no-index","--no-deps",relay,matrix[("packaging","main")][0]])
# Linux active runtime closure; check the wheel's actual active metadata in the relay audit below.
keys=[("pandas","main"),("numpy","main"),("python-dateutil","main"),("six","main")]
relay=p/"checker/bin/wheel-relay"
run([relay,"--version"]); run([relay,"target","--output","target.json"]); run([relay,"marker-env","--output","markers.json"])
def mk(label,ks,expect):
 house=p/(label+"-house");house.mkdir()
 rows=[]
 for k in ks:
  local,record=matrix[k]; (house/local.name).write_bytes(local.read_bytes()); rows.append(record)
 (p/(label+".json")).write_text(json.dumps({"schema":1,"packages":rows}))
 x=run([relay,"bundle","--wheelhouse",house,"--lock",label+".json","--target","target.json","--output",label+"-bundle"],expect)
 return x
mk("full",keys,0); mk("omit",[k for k in keys if k[0]!="numpy"],0)
for label in ["full","omit"]:
 run([relay,"verify","--bundle",label+"-bundle","--trusted-lock",label+".json","--trusted-target","target.json"])
x=run([relay,"check-deps","--bundle","full-bundle","--trusted-lock","full.json","--marker-env","markers.json"])
assert json.loads(x.stdout)=={"status":"pass","scope":"base-metadata-only","runtime_proven":False,"wheels":4,"active_dependency_edges":3}
x=run([relay,"check-deps","--bundle","omit-bundle","--trusted-lock","omit.json","--marker-env","markers.json"],1)
assert "pandas: missing required numpy" in x.stderr
wrong=mk("wrong",[("numpy","win") if k[0]=="numpy" else k for k in keys],1)
assert "numpy==2.4.6: no target-compatible wheel; found numpy-2.4.6-cp312-cp312-win_amd64.whl; add a pinned wheel for linux-x86_64 / Python 3.12" in wrong.stderr
print("MATCHED_BUNDLE_PASS",flush=True)
unshare=shutil.which("unshare")
try:
 probe=subprocess.run([unshare,"-Urn","true"],capture_output=True,text=True) if unshare else None
except FileNotFoundError:
 probe=None
if probe is not None and probe.returncode==0:
 opt="netns"
else:
 opt="pip"
 print("NETWORK_NAMESPACE_UNAVAILABLE",probe.stderr if probe is not None else "unshare not found",flush=True)
x=run([relay,"install","--bundle","full-bundle","--trusted-lock","full.json","--venv",p/"targetvenv","--isolation",opt,"--smoke-import","pandas","--smoke-import","numpy","--receipt",p/"receipt.json"])
receipt=json.loads((p/"receipt.json").read_text()); assert receipt["network_isolated"]==(opt=="netns")
assert receipt["pip_check"]=="pass" and receipt["smoke_imports"]==["pandas","numpy"]
print("INSTALL_RECEIPT",json.dumps({k:receipt[k] for k in ("network_isolated","pip_check","smoke_imports")}),flush=True)
args=[p/"targetvenv/bin/python","-B","-c","import runpy; raise SystemExit(runpy.run_path('sample.py')['main']())"]
if opt=="netns":args=[unshare,"-Urn",*args]
x=run(args); assert "pandas 3.0.3 / mean score = 84.3" in x.stdout
print("RUNTIME_SAMPLE_PASS",opt,flush=True)
PY
python3.12 -I -B pilot.py
```

`MATCHED_BUNDLE_PASS` means only the structural, dependency, and wheel selection assertions passed. `INSTALL_RECEIPT` is emitted after an actual fresh install, and `RUNTIME_SAMPLE_PASS netns` means the sample ran in another network namespace (or `RUNTIME_SAMPLE_PASS pip` with `NETWORK_NAMESPACE_UNAVAILABLE` means it ran without kernel isolation). In the tested Linux network-namespace run the sample printed the three rows and `pandas 3.0.3 / mean score = 84.3`. Inspect `receipt.json` for the actual isolation mode. The metadata audit alone deliberately reports `runtime_proven: false`. The script takes real interpreter marker values; leave `markers.json` local unless you have reviewed the host details it contains.

This is a reproducible pilot, not evidence that pyappdist maintainers or users adopted Wheel Relay.
