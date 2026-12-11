"""Create tiny deterministic valid wheels for the network-free Wheel Relay demo."""
import argparse
import base64
import csv
import hashlib
import io
import json
from pathlib import Path
import zipfile

def wheel(wheelhouse, name, version="1.0", dep=None, tag="py3-none-any", body=None, unsafe=None, requires_python=None, build=None):
    project = name.replace("-", "_")
    info = f"{project}-{version}.dist-info"
    files = {
        f"{project}/__init__.py": (body or f'NAME = "{name}"\n').encode(),
        f"{info}/METADATA": (f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
                             + (f"Requires-Dist: {dep}\n" if dep else "")
                             + (f"Requires-Python: {requires_python}\n" if requires_python else "") + "\n").encode(),
        f"{info}/WHEEL": f"Wheel-Version: 1.0\nGenerator: wheel-relay-fixture\nRoot-Is-Purelib: true\nTag: {tag}\n".encode()
                          + (f"Build: {build}\n".encode() if build is not None else b""),
    }
    if unsafe:
        files[unsafe] = b"must not be written"
    record = io.StringIO(newline="")
    out = csv.writer(record, lineterminator="\n")
    for k, v in sorted(files.items()):
        h = base64.urlsafe_b64encode(hashlib.sha256(v).digest()).decode("ascii").rstrip("=")
        out.writerow((k, "sha256=" + h, len(v)))
    out.writerow((f"{info}/RECORD", "", ""))
    files[f"{info}/RECORD"] = record.getvalue().encode()
    build_part = f"{build}-" if build is not None else ""
    path = wheelhouse / f"{project}-{version}-{build_part}{tag}.whl"
    with zipfile.ZipFile(path, "x") as z:
        for k, v in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(k), v)
    return {"name": name, "version": version, "sha256": [hashlib.sha256(path.read_bytes()).hexdigest()]}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    o = p.parse_args().output
    o.mkdir(exist_ok=False)
    wh = o / "wheelhouse"
    wh.mkdir()
    packages = [wheel(wh, "relay-demo-dep"), wheel(wh, "relay-demo-app", dep="relay-demo-dep==1.0")]
    (o / "trusted-lock.json").write_text(json.dumps({"schema": 1, "packages": packages}, indent=2) + "\n")
    print(f"Created two synthetic wheels and independent lock in {o}")

if __name__ == "__main__":
    main()
