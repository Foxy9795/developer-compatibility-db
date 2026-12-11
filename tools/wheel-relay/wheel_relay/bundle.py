"""Build and verify deterministic bundles without running the supplied wheels."""
import email.parser
import email.policy
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
import zipfile

from .model import (
    HEX, RelayError, Requirement, Version, canonical, canonicalize_name, digest, lock, plain_directory,
    plain_file, profile, read_json, require_fields, sha256, wheel_identity,
)

MAX_ZIP_ENTRIES = 100_000
MAX_UNPACKED = 16 * 1024**3
MAX_WHEELS = 50_000
ROOT_FILES = {"manifest.json", "lock.json", "target.json", "wheels"}

def inspect_wheel(path, expected_name, expected_ver):
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        if len(infos) > MAX_ZIP_ENTRIES or sum(x.file_size for x in infos) > MAX_UNPACKED:
            raise RelayError(f"{path.name}: wheel exceeds archive limits")
        paths = set()
        metadata = []
        for info in infos:
            raw = info.filename
            p = PurePosixPath(raw)
            if (not raw or p.is_absolute() or "\\" in raw or ":" in raw or
                any(x in {"", ".", ".."} for x in raw.rstrip("/").split("/")) or
                info.flag_bits & 1 or stat.S_ISLNK(info.external_attr >> 16)):
                raise RelayError(f"{path.name}: unsafe archive entry {raw!r}")
            key = p.as_posix().casefold()
            if key in paths:
                raise RelayError(f"{path.name}: duplicate archive entry {raw!r}")
            paths.add(key)
            if len(p.parts) == 2 and p.parts[0].endswith(".dist-info") and p.name == "METADATA":
                metadata.append(info)
        if len(metadata) != 1 or metadata[0].file_size > 1024 * 1024:
            raise RelayError(f"{path.name}: expected exactly one bounded .dist-info/METADATA")
        metadata_file = metadata[0].filename
        for suffix in ("WHEEL", "RECORD"):
            if metadata_file.removesuffix("METADATA").casefold() + suffix.casefold() not in paths:
                raise RelayError(f"{path.name}: missing {suffix} in .dist-info")
        m = email.parser.BytesParser(policy=email.policy.default).parsebytes(z.read(metadata[0]), headersonly=True)
        names, versions = m.get_all("Name", []), m.get_all("Version", [])
        for req in m.get_all("Requires-Dist", []):
            if Requirement(str(req)).url is not None:
                raise RelayError(f"{path.name}: direct URL dependencies are not permitted in an offline bundle")
        if len(names) != 1 or len(versions) != 1 or canonicalize_name(str(names[0])) != expected_name or str(Version(str(versions[0]))) != expected_ver:
            raise RelayError(f"{path.name}: metadata name/version disagrees with filename and lock")
        return m

def select(wheelhouse, pins, target):
    plain_directory(wheelhouse)
    search = {p["name"]: [] for p in pins["packages"]}
    for i, f in enumerate(wheelhouse.iterdir(), 1):
        if i > MAX_WHEELS:
            raise RelayError("Wheelhouse has too many directory entries")
        if f.suffix != ".whl":
            continue
        name, version, build_tag, tags = wheel_identity(f.name)
        if name in search:
            plain_file(f)
            search[name].append((f, version, build_tag, tags))
    order = {tag: i for i, tag in enumerate(target["tags"])}
    for pin in pins["packages"]:
        name, version = pin["name"], pin["version"]
        available = search[name]
        exact = [w for w in available if Version(w[1]) == Version(version)]
        compatible = [w for w in exact if order.keys() & w[3]]
        if not compatible:
            present = ", ".join(w[0].name for w in sorted(exact or available)[:4]) or "none"
            raise RelayError(f"{name}=={version}: no target-compatible wheel; found {present}; add a pinned wheel for {target['platform']} / Python {target['python']}")
        candidates = [(min(order[t] for t in tags if t in order), build_tag, f.name, f)
                      for f, _, build_tag, tags in compatible]
        # Stable sorts preserve the filename tie-break when both ranks match.
        # The lowest target-tag rank wins; the highest (numeric, suffix) build
        # tag breaks ties, with an absent build tag sorting below a tagged wheel.
        candidates.sort(key=lambda candidate: candidate[2])
        candidates.sort(key=lambda candidate: (-candidate[0], candidate[1]), reverse=True)
        for _, _, _, f in candidates:
            h = sha256(f)
            if h in pin["sha256"]:
                inspect_wheel(f, name, wheel_identity(f.name)[1])
                yield pin, f, h
                break
        else:
            choices = ", ".join(f.name for _, _, _, f in candidates[:4])
            raise RelayError(f"{name}=={version}: target-compatible wheel hash is not in the trusted lock ({choices}); obtain the pinned artifact")

def build(wheelhouse, out, pins, target):
    if out.exists() or out.is_symlink():
        raise RelayError(f"Bundle path already exists: {str(out)!r}")
    plain_directory(out.absolute().parent)
    selected = list(select(wheelhouse, pins, target))
    entries = []
    with tempfile.TemporaryDirectory(prefix=".wheel-relay-", dir=out.absolute().parent) as scratch:
        staged = Path(scratch) / "bundle"
        staged.mkdir()
        (staged / "wheels").mkdir()
        for pin, src, h in selected:
            to = staged / "wheels" / src.name
            shutil.copyfile(src, to)
            if sha256(to) != h:
                raise RelayError(f"{src.name}: source changed while copying; rebuild")
            entries.append({"name": pin["name"], "version": pin["version"], "file": src.name,
                            "bytes": to.stat().st_size, "sha256": h})
        manifest = {"schema": 1, "lock_sha256": digest(pins), "target_sha256": digest(target),
                    "entries": entries}
        for name, data in (("manifest", manifest), ("lock", pins), ("target", target)):
            (staged / f"{name}.json").write_bytes(canonical(data))
        verify(staged, pins, target)
        if out.exists() or out.is_symlink():
            raise RelayError(f"Bundle path appeared during build: {str(out)!r}")
        # No work is performed inside an existing output. The directory is moved after validation.
        staged.rename(out)
    return manifest

def verify(bundle, expected_lock=None, expected_profile=None, *, inspect=None):
    plain_directory(bundle)
    names = {f.name for f in bundle.iterdir()}
    if names != ROOT_FILES:
        raise RelayError(f"Bundle layout mismatch; missing {sorted(ROOT_FILES-names)}, unexpected {sorted(names-ROOT_FILES)}")
    plain_directory(bundle / "wheels")
    manifest = read_json(bundle / "manifest.json")
    require_fields(manifest, "schema lock_sha256 target_sha256 entries", "Bundle manifest")
    pins = lock(read_json(bundle / "lock.json"))
    target = profile(read_json(bundle / "target.json"))
    if digest(pins) != manifest["lock_sha256"] or digest(target) != manifest["target_sha256"]:
        raise RelayError("Bundle lock or target digest differs from manifest")
    if expected_lock is not None and digest(pins) != digest(expected_lock):
        raise RelayError("Bundle does not match the independent trusted lock")
    if expected_profile is not None and digest(target) != digest(expected_profile):
        raise RelayError("Bundle does not match the independent trusted target")
    required = {p["name"]: p for p in pins["packages"]}
    found = set()
    files = set()
    entries = manifest["entries"]
    if not isinstance(entries, list) or len(entries) != len(required):
        raise RelayError("Manifest wheel count does not match the lock")
    for e in entries:
        require_fields(e, "name version file bytes sha256", "Wheel entry")
        name, version, _, tags = wheel_identity(e["file"])
        if name in found or e["file"] in files or name not in required or name != e["name"]:
            raise RelayError(f"{e['file']}: duplicate wheel or package identity not in lock")
        pin = required[name]
        if e["version"] != pin["version"] or Version(version) != Version(pin["version"]):
            raise RelayError(f"{e['file']}: version does not match lock")
        if not tags.intersection(target["tags"]):
            raise RelayError(f"{e['file']}: incompatible with target")
        path = bundle / "wheels" / e["file"]
        if not path.exists() and not path.is_symlink():
            raise RelayError(f"Missing wheel: {e['file']} for {name}=={pin['version']}; rebuild the bundle")
        plain_file(path)
        h = e["sha256"]
        if (not isinstance(h, str) or not HEX.fullmatch(h) or h not in pin["sha256"] or
                type(e["bytes"]) is not int or path.stat().st_size != e["bytes"] or sha256(path) != h):
            raise RelayError(f"{e['file']}: size or SHA-256 mismatch; do not install")
        metadata = inspect_wheel(path, name, version)
        if inspect is not None:
            inspect(name, metadata)
        found.add(name)
        files.add(e["file"])
    extra = {p.name for p in (bundle / "wheels").iterdir()} - files
    if extra:
        raise RelayError(f"Untracked files in wheel bundle: {sorted(extra)[:8]}")
    return manifest, target
