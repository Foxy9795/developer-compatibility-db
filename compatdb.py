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
from platform import python_version
import re
import sys
from urllib.request import Request, urlopen

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.tags import parse_tag, sys_tags
from packaging.utils import InvalidWheelFilename, canonicalize_name, parse_wheel_filename
from packaging.version import InvalidVersion, Version

LIMIT = 8 * 1024 * 1024
NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,198}[A-Za-z0-9])?")
TARGET_ID = re.compile(r"[A-Za-z0-9_.-]{1,80}")
MAX_TARGET_TAGS = 5000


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


def native_target(target_id, required=True):
    if not TARGET_ID.fullmatch(target_id):
        raise ValueError("invalid target id")
    tags = list(dict.fromkeys(map(str, sys_tags())))
    if not tags or len(tags) > MAX_TARGET_TAGS:
        raise ValueError("expected a nonempty bounded tag list")
    return {"id": target_id, "python": str(Version(python_version())),
            "tags": tags, "required": required}


def assemble_matrix(pins, targets):
    packages = []
    for pin in pins:
        name, separator, version = pin.partition("==")
        if not separator:
            raise ValueError("expected a pin in NAME==VERSION form")
        normalized_name, normalized_version = release_identity(name, version)
        packages.append({"name": normalized_name, "version": str(normalized_version)})
    matrix = {"schema_version": 1, "packages": packages, "targets": targets}
    validate_matrix(matrix)
    return matrix


def validate_matrix(obj):
    if obj["schema_version"] != 1:
        raise ValueError("unsupported matrix schema")
    pins = [key(p["name"], p["version"]) for p in obj["packages"]]
    targets = {}
    for spec in obj["targets"]:
        tid = spec["id"]
        if not isinstance(tid,str) or not TARGET_ID.fullmatch(tid) or tid in targets:
            raise ValueError("invalid or duplicate target id")
        version = Version(spec["python"])
        tags = spec["tags"]
        if not isinstance(tags,list) or not tags or len(tags) > MAX_TARGET_TAGS:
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
        spec = f["requires_python"]
        if spec is None:
            spec = s.get("project_requires_python") or ""
        try:
            python_allowed = SpecifierSet(spec).contains(py, prereleases=True)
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
    status = ("matching-wheel" if wheels else "unobserved" if reasons["metadata-invalid"] else
              "source-only" if sdists else "no-compatible-artifact")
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


def diff(before,after):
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
    return {"schema_version":1,"changes":changes}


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
    target = sp.add_parser("target", help="export this interpreter’s wheel tags for a matrix")
    target.add_argument("--id", required=True, help="target identifier to use in the matrix")
    target.add_argument("--out", required=True, help="new JSON file to create")
    target.add_argument("--optional", action="store_true", help="make this target advisory")
    matrix = sp.add_parser("matrix", help="create a matrix from exact pins and exported targets")
    matrix.add_argument("--pin", action="append", required=True, metavar="NAME==VERSION")
    matrix.add_argument("--target", action="append", required=True, metavar="TARGET.json")
    matrix.add_argument("--out", required=True, help="new matrix file to create")
    for verb in ("check","explain"):
        sub=sp.add_parser(verb)
        sub.add_argument("--matrix",required=True);sub.add_argument("--snapshot",action="append",default=[])
        if verb=="check": sub.add_argument("--format",choices=("json","csv","text"),default="text")
        else: sub.add_argument("--target",required=True);sub.add_argument("--package",required=True)
    d=sp.add_parser("diff");d.add_argument("before");d.add_argument("after")
    a=p.parse_args(argv)
    try:
        if a.cmd=="capture":
            s=capture(a.package,a.version)
            safe_write(a.out,output(s,"json"))
            return 0
        if a.cmd == "target":
            safe_write(a.out, output(native_target(a.id, required=not a.optional), "json"))
            return 0
        if a.cmd == "matrix":
            matrix = assemble_matrix(a.pin, [read(path) for path in a.target])
            safe_write(a.out, output(matrix, "json"))
            return 0
        if a.cmd=="diff":
            print(output(diff(read(a.before),read(a.after)),"json"),end="")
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

