"""Create portable Git object fixtures without materializing problematic paths."""
from pathlib import Path
import subprocess

def git(repo, *args, data=None):
    return subprocess.run(["git", "-C", str(repo), *args], input=data, check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout

def create(repo, filenames, parent=None):
    blob = git(repo,"hash-object","-w","--stdin",data=b"fixture bytes\n").strip()
    layout = {}
    for name in filenames:
        parts = name.split("/")
        level = layout
        for part in parts[:-1]:
            level = level.setdefault(part, {})
        level[parts[-1]] = None
    def write(node):
        lines = []
        for part, value in sorted(node.items()):
            kind, oid = (b"040000 tree",write(value)) if value is not None else (b"100644 blob",blob)
            lines.append(kind+b" "+oid+b"\t"+part.encode("utf-8", "surrogateescape")+b"\0")
        return git(repo,"mktree","-z",data=b"".join(lines)).strip()
    flags = ("-p", parent) if parent else ()
    return git(repo,"-c","user.name=Fixture","-c","user.email=fixture@example.invalid","commit-tree",
               write(layout).decode(),*flags,data=b"fixture\n").strip().decode()

def make(repo, groups):
    repo = Path(repo)
    repo.mkdir()
    git(repo,"init","--bare","-q")
    ids = {}
    for name, paths in groups.items():
        oid = create(repo, paths, next(reversed(ids.values())) if ids else None)
        git(repo,"update-ref",f"refs/heads/{name}",oid)
        ids[name] = oid
    return ids
