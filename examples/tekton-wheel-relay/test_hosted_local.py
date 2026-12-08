"""Replay exact staged/audit scripts against projected symlinks outside Kubernetes."""
import base64
from pathlib import Path
import json
import re
import subprocess
import sys
import tempfile

from add_runtime import patch


def project(cm, paths, target):
    backing = target / "..snapshot"
    backing.mkdir(parents=True)
    for path in paths:
        dest = backing / path["path"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(base64.b64decode(cm["binaryData"][path["key"]], validate=True))
    for path in sorted(backing.iterdir()):
        (target / path.name).symlink_to(path, target_is_directory=path.is_dir())


def main():
    data, wheels = map(Path, sys.argv[1:])
    fixture = patch(json.loads(data.read_text()), wheels, "wheel-relay-e2e-hosted")
    cms = {o["metadata"]["name"]: o for o in fixture["items"] if o["kind"] == "ConfigMap"}
    sa = next(o for o in fixture["items"] if o["kind"] == "ServiceAccount")
    assert sa["automountServiceAccountToken"] is False
    assert all(o["immutable"] for o in cms.values())
    with tempfile.TemporaryDirectory() as d:
        for task in (o for o in fixture["items"] if o["kind"] == "Task"):
            root = Path(d) / task["metadata"]["name"]
            out = root / "out"
            out.mkdir(parents=True)
            mounts = {"/audit-input": out}
            staged, audit = task["spec"]["steps"]
            assert audit["volumeMounts"] == [
                {"name": "stage", "mountPath": "/audit-input", "readOnly": True}]
            volumes = {v["name"]: v for v in task["spec"]["volumes"]}
            for m in staged["volumeMounts"]:
                if m["name"] == "stage":
                    continue
                assert m["readOnly"]
                cv = volumes[m["name"]]["configMap"]
                mounted = root / m["name"]
                project(cms[cv["name"]], cv["items"], mounted)
                mounts[m["mountPath"]] = mounted
            def run(step):
                script = step["script"]
                script = re.sub(r"/audit-input|/fixture/(bundle|trust|runtime)",
                                lambda match: str(mounts[match.group()]), script)
                return subprocess.run(["sh", "-ec", script], capture_output=True, text=True)
            a = run(staged)
            assert a.returncode == 0, (a.stdout, a.stderr)
            b = run(audit)
            if task["metadata"]["name"].endswith("-incomplete"):
                assert b.returncode == 1 and "missing required relay-demo-dep==1.0" in b.stderr, b
            else:
                receipt = json.loads(b.stdout)
                assert b.returncode == 0 and receipt["runtime_proven"] is False and receipt["active_dependency_edges"] == 1, b
            print(task["metadata"]["name"], "stage=0", "audit="+str(b.returncode))


if __name__ == "__main__":
    main()
