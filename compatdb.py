"""Compare pinned Python artifacts with an explicit, offline CI target matrix."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re
import sys
from urllib.request import Request, urlopen

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.tags import parse_tag
from packaging.utils import (InvalidSdistFilename, InvalidWheelFilename, canonicalize_name,
                             parse_sdist_filename, parse_wheel_filename)
from packaging.version import InvalidVersion, Version

LIMIT = 8 * 1024 * 1024
NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,198}[A-Za-z0-9])?")


def release_identity(name, version):
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError("invalid package name")
    if not isinstance(version, str) or len(version) > 100:
        raise ValueError("invalid release version")
    return canonicalize_name(name), Version(version)


def key(name, version):
    # Stored pin text is part of existing receipt digests.
    name, parsed = release_identity(name, version)
    return f"{name}=={parsed}"


def pin_identity(pin):
    return release_identity(*pin.split("=="))


def normalized_digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=True,
                                     separators=(",", ":")).encode()).hexdigest()


def capture(name, version, *, raw=None, observed=None):
    pin = key(name, version)
    source = "https://pypi.org/pypi/" + pin.replace("==", "/") + "/json"
    if raw is None:
        req = Request(source, headers={"User-Agent": "developer-compatibility-db/0.1"})
        with urlopen(req, timeout=15) as response:
            if response.url != source:
                raise ValueError("unexpected response URL")
            raw = response.read(LIMIT + 1)
        input_kind = "pypi-https"
    else:
        input_kind = "local-response"
    if len(raw) > LIMIT:
        raise ValueError("metadata exceeds size limit")
    payload = json.loads(raw)
    info = payload["info"]
    if release_identity(info["name"], info["version"]) != pin_identity(pin):
        raise ValueError("response does not match the requested release")
    files = []
    for f in payload["urls"]:
        filename = f["filename"]
        if not isinstance(filename, str) or not filename or any(c in filename for c in "/\\\r\n"):
            raise ValueError("invalid artifact filename")
        kind = f.get("packagetype")
        if kind not in ("bdist_wheel", "sdist"):
            continue
        requires = f.get("requires_python")
        if requires is not None and not isinstance(requires, str):
            raise ValueError("invalid artifact Requires-Python")
        digest = f.get("digests", {}).get("sha256")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("artifact lacks a valid SHA-256 digest")
        if not isinstance(f.get("yanked"), bool):
            raise ValueError("artifact yanked status is unknown")
        files.append({"filename": filename, "kind": kind, "requires_python": requires,
                      "yanked": f["yanked"], "sha256": digest})
    if len({x["filename"] for x in files}) != len(files):
        raise ValueError("duplicate artifact name")
    body = {"schema_version": 1, "pin": pin, "source": source, "input_kind": input_kind,
            "observed_utc": observed or datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "raw_response_sha256": hashlib.sha256(raw).hexdigest(),
            "project_requires_python": info.get("requires_python"),
            "artifacts": sorted(files, key=lambda f:f["filename"])}
    return dict(body, snapshot_sha256=normalized_digest(body))


def checked_snapshot(s):
    body = {k:v for k,v in s.items() if k != "snapshot_sha256"}
    if s["schema_version"] != 1 or normalized_digest(body) != s["snapshot_sha256"]:
        raise ValueError("snapshot schema invalid or digest does not match")
    name, version = s["pin"].split("==")
    if key(name,version) != s["pin"] or not isinstance(s["artifacts"],list):
        raise ValueError("invalid snapshot pin or artifacts")
    return s


def validate_matrix(obj):
    if obj["schema_version"] != 1:
        raise ValueError("unsupported matrix schema")
    pins = [key(p["name"], p["version"]) for p in obj["packages"]]
    targets = {}
    for spec in obj["targets"]:
        tid = spec["id"]
        if not isinstance(tid,str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}",tid) or tid in targets:
            raise ValueError("invalid or duplicate target id")
        version = Version(spec["python"])
        tags = spec["tags"]
        if not isinstance(tags,list) or not tags or len(tags) > 5000:
            raise ValueError("expected a nonempty bounded tag list")
        if any(not re.fullmatch(r"[A-Za-z0-9_.]+-[A-Za-z0-9_.]+-[A-Za-z0-9_.]+",t)
               or t.count(".")>20 for t in tags):
            raise ValueError("invalid target compatibility tag")
        required = spec.get("required", True)
        if not isinstance(required,bool):
            raise ValueError("required must be boolean")
        targets[tid] = version,frozenset().union(*(parse_tag(t) for t in tags)),required
    if not pins or len(pins) != len({pin_identity(pin) for pin in pins}) or not targets:
        raise ValueError("matrix must contain unique packages and targets")
    return pins, targets


def cell(s, pin, target_id, policy):
    py, tags, required = policy
    common = {"pin":pin,"target":target_id,"python":str(py),"required":required}
    if s is None:
        return dict(common,status="unobserved",reasons={"snapshot-missing":1},evidence=None,
                    matching_wheels=[],source_distributions=[])
    wheels=[]; sdists=[]; reasons=Counter()
    name, version = pin.split("==")
    for f in s["artifacts"]:
        if f["yanked"]:
            reasons["yanked"] += 1
            continue
        if f["kind"] == "sdist":
            try:
                sn, sv = parse_sdist_filename(f["filename"])
                if sn != name or sv != Version(version):
                    raise InvalidSdistFilename("source distribution pin mismatch")
            except InvalidSdistFilename:
                reasons["metadata-invalid"] += 1
                continue
        # The project-level value is advisory; it may describe a different
        # upload. Capture normalizes absent raw per-file metadata to null.
        spec = f.get("requires_python")
        if "requires_python" not in f or (spec is not None and not isinstance(spec, str)):
            reasons["metadata-invalid"] += 1
            continue
        try:
            python_allowed = SpecifierSet("" if spec is None else spec).contains(py, prereleases=True)
        except InvalidSpecifier:
            reasons["metadata-invalid"] += 1
            continue
        if not python_allowed:
            reasons["requires-python"] += 1
            continue
        if f["kind"] == "sdist":
            sdists.append(f["filename"])
            continue
        try:
            wn,wv,_,wt = parse_wheel_filename(f["filename"])
            if wn != name or wv != Version(version):
                raise InvalidWheelFilename("wheel pin mismatch")
        except InvalidWheelFilename:
            reasons["metadata-invalid"] += 1
            continue
        match = sorted(map(str, wt & tags))
        if match:
            wheels.append({"filename":f["filename"],"tags":match,"sha256":f["sha256"]})
        else:
            reasons["tags-do-not-match"] += 1
    status = ("matching-wheel" if wheels else "source-only" if sdists else
              "unobserved" if reasons["metadata-invalid"] else "no-compatible-artifact")
    receipts = {k:s[k] for k in ("source","input_kind","observed_utc","snapshot_sha256")}
    return dict(common,status=status,reasons=dict(reasons),evidence=receipts,
                matching_wheels=wheels,source_distributions=sdists)


def check(matrix, snapshots):
    pins, targets = validate_matrix(matrix)
    by_pin = {}
    for snapshot in snapshots:
        s = checked_snapshot(snapshot)
        identity = pin_identity(s["pin"])
        if identity in by_pin:
            raise ValueError("provide only one snapshot per pinned release")
        by_pin[identity] = s
    cells = []
    for pin in pins:
        snapshot = by_pin.get(pin_identity(pin))
        cells.extend(cell(snapshot, pin, t, policy) for t, policy in targets.items())
    required = [c for c in cells if c["required"]]
    code = (2 if any(c["status"] == "unobserved" for c in required) else
            1 if any(c["status"] != "matching-wheel" for c in required) else 0)
    return {"schema_version":1,"scope":"pinned top-level release wheel evidence only",
            "summary":dict(Counter(c["status"] for c in cells)),
            "exit_code":code,"cells":cells}


def diff(before,after, *, details=False):
    if before["schema_version"]!=1 or after["schema_version"]!=1:
        raise ValueError("unsupported result schema")
    left = {(c["pin"].split("==")[0],c["target"]):c for c in before["cells"]}
    right = {(c["pin"].split("==")[0],c["target"]):c for c in after["cells"]}
    if len(left)!=len(before["cells"]) or len(right)!=len(after["cells"]):
        raise ValueError("diff requires one pin per package in each input")
    changes=[]
    for k in sorted(left.keys()|right.keys()):
        a,b=left.get(k),right.get(k)
        if (a and a["status"])==(b and b["status"]):
            continue
        changes.append({"package":k[0],"target":k[1],
                        "before":a and a["status"],"after":b and b["status"]})
    result = {"schema_version":1,"changes":changes}
    if details:
        result["details"] = _detailed_changes(before["cells"],after["cells"])
    return result


def _recorded_filename(value):
    if (not isinstance(value,str) or not value or
            any(c in value for c in ("/",chr(92),chr(13),chr(10)))):
        raise ValueError("invalid artifact filename in detailed diff")
    return value


def _receipt_digest(cell):
    evidence = cell.get("evidence")
    if evidence is None:
        return None
    if not isinstance(evidence,dict):
        raise ValueError("invalid observation evidence in detailed diff")
    sha = evidence.get("snapshot_sha256")
    source = evidence.get("source")
    kind = evidence.get("input_kind")
    observed = evidence.get("observed_utc")
    if "snapshot_sha256" in evidence and (
            not isinstance(sha,str) or not re.fullmatch(r"[0-9a-f]{64}",sha)):
        raise ValueError("invalid snapshot SHA-256 in detailed diff")
    if "source" in evidence:
        href = re.fullmatch(r"https://pypi[.]org/pypi/([^/?#]+)/([^/?#]+)/json",source)             if isinstance(source,str) else None
        if href is None or release_identity(*href.groups()) != pin_identity(cell["pin"]):
            raise ValueError("invalid or mismatched receipt source in detailed diff")
    if "input_kind" in evidence and kind not in ("pypi-https","local-response"):
        raise ValueError("invalid receipt input kind in detailed diff")
    if "observed_utc" in evidence:
        captured = datetime.fromisoformat(observed) if isinstance(observed,str) else None
        if captured is None or captured.utcoffset() is None:
            raise ValueError("invalid receipt observation timestamp in detailed diff")
    return sha if all(x is not None for x in (sha,source,kind,observed)) else None


def _recorded_inventory(cell):
    if cell is None:
        return "absent",{},set(),None
    status = cell["status"]
    if status not in ("matching-wheel","source-only","no-compatible-artifact","unobserved"):
        raise ValueError("invalid check status in detailed diff")
    wheels,sdists = {},set()
    pin_name,pin_version = pin_identity(cell["pin"])
    invalid_identity = False
    wheel_list = cell.get("matching_wheels")
    sdist_list = cell.get("source_distributions")
    if any(x is not None and not isinstance(x,list) for x in (wheel_list,sdist_list)):
        raise ValueError("expected artifact lists in detailed diff")
    for wheel in wheel_list or []:
        name = _recorded_filename(wheel["filename"])
        if name in wheels:
            raise ValueError("duplicate artifact filename in detailed diff")
        sha,tags = wheel.get("sha256"),wheel.get("tags")
        if sha is not None and (not isinstance(sha,str) or not re.fullmatch(r"[0-9a-f]{64}",sha)):
            raise ValueError("invalid wheel SHA-256 in detailed diff")
        if tags is not None and (not isinstance(tags,list) or
                                 any(not isinstance(t,str) for t in tags)):
            raise ValueError("invalid matching tags in detailed diff")
        try:
            n,v,_,filename_tags = parse_wheel_filename(name)
            invalid_identity |= (n,v) != (pin_name,pin_version)
            if tags is not None:
                invalid_identity |= not tags or not set(tags).issubset(map(str,filename_tags))
        except InvalidWheelFilename:
            invalid_identity = True
        wheels[name] = {"sha256":sha,"tags":None if tags is None else sorted(set(tags))}
    for name in sdist_list or []:
        name = _recorded_filename(name)
        if name in sdists or name in wheels:
            raise ValueError("duplicate artifact filename in detailed diff")
        try:
            invalid_identity |= parse_sdist_filename(name) != (pin_name,pin_version)
        except InvalidSdistFilename:
            invalid_identity = True
        sdists.add(name)
    digest = _receipt_digest(cell)
    if digest is not None and wheel_list is not None and sdist_list is not None:
        compatible = ((status == "matching-wheel" and bool(wheels)) or
                      (status == "source-only" and not wheels and bool(sdists)) or
                      (status == "no-compatible-artifact" and not wheels and not sdists) or
                      (status == "unobserved" and not wheels))
        if not compatible:
            raise ValueError("check status contradicts recorded inventory in detailed diff")
    if status == "unobserved" or invalid_identity or (cell.get("reasons") or {}).get("metadata-invalid"):
        state = "unobserved"
    elif digest is None or wheel_list is None or sdist_list is None:
        state = "legacy-missing"
    else:
        state = "observed"
    return state,wheels,sdists,digest


def _index_detailed(cells):
    indexed = {}
    for cell in cells:
        name,version = pin_identity(cell["pin"])
        python = Version(cell["python"]) if cell.get("python") is not None else None
        required = cell.get("required")
        if required is not None and not isinstance(required,bool):
            raise ValueError("required must be boolean in detailed diff")
        key = name,cell["target"]
        if key in indexed:
            raise ValueError("diff requires one pin per package in each input")
        indexed[key] = cell,(version,python,required),_recorded_inventory(cell)
    return indexed


def _detailed_changes(before,after):
    left,right = _index_detailed(before),_index_detailed(after)
    empty = None,(None,None,None),_recorded_inventory(None)
    rows = []
    for package,target in sorted(left.keys() | right.keys()):
        a,ap,(aobs,aw,asd,adig) = left.get((package,target),empty)
        b,bp,(bobs,bw,bsd,bdig) = right.get((package,target),empty)
        astatus,bstatus = a and a["status"],b and b["status"]
        policy = {}
        if a is not None and b is not None:
            for field,x,y in zip(("pin","python","required"),ap,bp):
                if x is not None and y is not None and x != y:
                    policy[field] = {"before":a[field],"after":b[field]}
        artifacts = None
        if aobs == bobs == "observed":
            wheel_changes = []
            for name in sorted(aw.keys() & bw.keys()):
                fields = {}
                for field in ("sha256","tags"):
                    old,new = aw[name][field],bw[name][field]
                    if old != new:
                        fields[field] = {"before":old,"after":new,
                            "comparison":"unobserved" if old is None or new is None else "changed"}
                if fields:
                    wheel_changes.append({"filename":name,**fields})
            artifacts = {
                "matching_wheels":{"added":sorted(bw.keys()-aw.keys()),
                                   "no_longer_matching":sorted(aw.keys()-bw.keys()),"changed":wheel_changes},
                "source_distributions":{"added":sorted(bsd-asd),"no_longer_matching":sorted(asd-bsd)},
            }
        changed = artifacts is not None and any(
            values for group in artifacts.values() for values in group.values())
        if astatus != bstatus or aobs != bobs or policy or changed:
            snapshot = ("unknown" if adig is None or bdig is None else
                        "same" if adig == bdig else "different")
            rows.append({"package":package,"target":target,"before":astatus,"after":bstatus,
                         "observation":{"before":aobs,"after":bobs},
                         "recorded_receipt":snapshot,"target_tags":"unreported",
                         "artifact_scope":"compatible-candidates-only",
                         "policy":policy,"artifacts":artifacts})
    return rows


def read(path):
    p=Path(path)
    with p.open("rb") as stream:
        b=stream.read(LIMIT+1)
    if len(b)>LIMIT:
        raise ValueError("input exceeds size limit")
    return json.loads(b)


def output(result, fmt):
    if fmt == "json":
        return json.dumps(result, ensure_ascii=True, indent=2) + "\n"
    if fmt == "csv":
        f=io.StringIO()
        fields=["pin","target","python","required","status","wheel_count","source_count"]
        w=csv.DictWriter(f,fieldnames=fields,lineterminator="\n")
        w.writeheader()
        for c in result["cells"]:
            row={k:c[k] for k in fields[:5]}
            row.update(wheel_count=len(c["matching_wheels"]),source_count=len(c["source_distributions"]))
            w.writerow(row)
        return f.getvalue()
    return "".join(f'{c["target"]:21} {c["pin"]:25} {c["status"]}\n' for c in result["cells"])


def safe_write(path, data):
    # Create-only by design: a refresh must never silently rewrite a receipt.
    with Path(path).open("x", encoding="utf-8", newline="\n") as f:
        f.write(data)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    sp=p.add_subparsers(dest="cmd",required=True)
    cap=sp.add_parser("capture",help="record a pinned PyPI release")
    cap.add_argument("package");cap.add_argument("version");cap.add_argument("--out",required=True)
    for verb in ("check","explain"):
        sub=sp.add_parser(verb)
        sub.add_argument("--matrix",required=True);sub.add_argument("--snapshot",action="append",default=[])
        if verb=="check": sub.add_argument("--format",choices=("json","csv","text"),default="text")
        else: sub.add_argument("--target",required=True);sub.add_argument("--package",required=True)
    d=sp.add_parser("diff");d.add_argument("before");d.add_argument("after")
    d.add_argument("--details",action="store_true",help="include recorded artifact and policy changes")
    a=p.parse_args(argv)
    try:
        if a.cmd=="capture":
            s=capture(a.package,a.version)
            safe_write(a.out,output(s,"json"))
            return 0
        if a.cmd=="diff":
            print(output(diff(read(a.before),read(a.after),details=a.details),"json"),end="")
            return 0
        result=check(read(a.matrix),[read(s) for s in a.snapshot])
        if a.cmd=="explain":
            matches=[c for c in result["cells"] if c["target"]==a.target and c["pin"].split("==")[0]==canonicalize_name(a.package)]
            if not matches: raise ValueError("package or target does not occur in the matrix")
            print(output({"schema_version":1,"cells":matches},"json"),end="")
            return 0
        print(output(result,a.format),end="")
        return result["exit_code"]
    except (ValueError,TypeError,OSError,KeyError,AttributeError,InvalidVersion) as exc:
        p.exit(2, f"{p.prog}: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())

