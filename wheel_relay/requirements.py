"""Import the hash-locked, target-flattened subset of pip requirements."""
import re
from .model import MAX_JSON, RelayError, lock, plain_file

PIN = re.compile(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9.!+_-]+)\Z", re.ASCII)
HASH = re.compile(r"--hash=sha256:([a-f0-9]{64})\Z", re.ASCII)

def from_requirements(path):
    plain_file(path)
    if path.stat().st_size > MAX_JSON:
        raise RelayError("Requirement input exceeds the 1 MiB limit")
    rows = []
    pending = None
    for lineno, original in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = original.strip()
        if not line or line.startswith("#"):
            continue
        line = re.split(r"\s+#", line, maxsplit=1)[0].rstrip()
        continued = line.endswith("\\")
        if pending is None:
            start = lineno
            pending = ""
        pending += " " + (line[:-1] if continued else line)
        if continued:
            continue
        parts = pending.split()
        pending = None
        head = PIN.fullmatch(parts[0]) if parts else None
        hashes = [HASH.fullmatch(part) for part in parts[1:]]
        if not head or not hashes or not all(hashes):
            raise RelayError(f"Line {start}: require NAME==VERSION with SHA-256 hashes only; flatten target markers first; URLs, includes, and index options are unsupported")
        rows.append({"name":head[1], "version":head[2], "sha256":[h[1] for h in hashes]})
    if pending is not None:
        raise RelayError("The last requirements line has an unfinished continuation")
    return lock({"schema":1, "packages":rows})
