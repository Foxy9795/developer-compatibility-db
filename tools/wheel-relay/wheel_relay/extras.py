"""Opt-in audit of pinned distribution metadata, never a resolver or installer."""
from collections import deque
from importlib import import_module
import re

from .model import (
    NAME, RelayError, Requirement, SpecifierSet, Version, canonicalize_name,
    digest, require_fields,
)

BACKEND = "packaging"
BACKEND_VERSION = "26.4"
PROFILE = f"metadata-scalar-{BACKEND}-{BACKEND_VERSION}-v1"
MARKER_VALUES = (
    "implementation_name implementation_version os_name platform_machine "
    "platform_release platform_system platform_version python_full_version "
    "platform_python_implementation python_version sys_platform"
)
SUPPORTED_METADATA = {"2.1", "2.2", "2.3", "2.4", "2.5"}
CANONICAL_EXTRA = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z", re.ASCII)
MAX_DECLARATIONS = 256
MAX_MARKER_WORK = 100_000
MAX_CONTEXTS = 32_768
MAX_RETAINED_HEADER_BYTES = 8 * 1024 * 1024
MAX_REQUIRES_DIST = 12_000
MAX_REQUIREMENT_BYTES = 8 * 1024
MAX_MARKER_NODES = 256
MAX_TOTAL_MARKER_NODES = 65_536


def backend_supported():
    # Do not accept a pip-vendored copy: its behavior and lifecycle belong to pip,
    # not to this narrowly specified audit. This applies only to opting in.
    package = Requirement.__module__.rsplit(".", 1)[0]
    return package == BACKEND and getattr(import_module(package), "__version__", None) == BACKEND_VERSION


def require_backend():
    if not backend_supported():
        raise RelayError(f"{PROFILE} requires standalone {BACKEND}=={BACKEND_VERSION}; "
                         "the default base-only audit has no such restriction")


class BoundedMetadata(dict):
    """Retain only the metadata this profile reads, with aggregate limits."""

    AUDITED = {"metadata-version", "requires-python", "provides-extra", "requires-dist"}
    STRUCTURED = AUDITED | {"name", "version"}

    def __init__(self):
        super().__init__()
        self.header_bytes = 0
        self.rows = 0

    def collect(self, name, fields):
        # verify() already limits each uncompressed METADATA member to 1 MiB.
        # Charge raw headers before retaining references; do not keep descriptions
        # or unrelated headers/bodies in the audit's metadata map.
        if fields.defects:
            raise RelayError(f"{name}: malformed core metadata header layout")
        for key, value in fields.raw_items():
            raw = value.encode("utf-8", "surrogateescape")
            field = key.lower()
            # email.policy.default can decode RFC 2047 into different machine
            # instructions than a core metadata parser reading literal UTF-8.
            if field in self.STRUCTURED and b"=?" in raw:
                raise RelayError(f"{name}: encoded-word syntax is unsupported in core metadata field {field}")
            try:
                raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise RelayError(f"{name}: core metadata headers are not valid UTF-8") from exc
            self.header_bytes += len(key.encode("ascii")) + len(raw) + 4
            if field == "requires-dist":
                if len(raw) > MAX_REQUIREMENT_BYTES:
                    raise RelayError(f"{name}: dependency metadata row exceeds the size limit")
                self.rows += 1
            if self.header_bytes > MAX_RETAINED_HEADER_BYTES or self.rows > MAX_REQUIRES_DIST:
                raise RelayError("Extra audit exceeds aggregate metadata header or dependency row limits")
        audited = {}
        for key in sorted(self.AUDITED):
            values = fields.get_all(key)
            if values:
                if any(getattr(value, "defects", ()) for value in values):
                    raise RelayError(f"{name}: malformed core metadata field {key}")
                audited[key] = values
        self[name] = audited


def extra_name(value):
    if not isinstance(value, str) or len(value) > 128 or not NAME.fullmatch(value):
        raise RelayError("Extra names must be bounded valid distribution-name tokens")
    return re.sub(r"[-_.]+", "-", value).lower()


def roots_from_intent(intent, trusted_lock, manifest, saved, installed):
    require_fields(
        intent, "schema profile trusted_lock_sha256 target_sha256 marker_env_sha256 roots",
        "Extra intent",
    )
    if intent["profile"] != PROFILE:
        raise RelayError("Unsupported extra intent profile")
    for key, value in (
        ("trusted_lock_sha256", digest(trusted_lock)),
        ("target_sha256", manifest["target_sha256"]),
        ("marker_env_sha256", digest(saved)),
    ):
        if intent[key] != value:
            raise RelayError(f"Extra intent {key} disagrees with audited inputs")
    roots = intent["roots"]
    if not isinstance(roots, dict) or not 1 <= len(roots) <= 1024:
        raise RelayError("Extra intent needs explicit root pins in the trusted lock")
    out = {}
    for raw, extras in roots.items():
        if not isinstance(raw, str) or not NAME.fullmatch(raw) or len(raw) > 128:
            raise RelayError("Extra intent has an invalid root pin name")
        root = canonicalize_name(raw)
        if root in out:
            raise RelayError(f"Extra intent has duplicate normalized root {root}")
        if root not in installed:
            raise RelayError(f"Extra intent root {root} is not pinned")
        if not isinstance(extras, list) or len(extras) > MAX_DECLARATIONS:
            raise RelayError(f"Extra intent root {root} requires a bounded list of extras")
        normalized = [extra_name(extra) for extra in extras]
        if len(set(normalized)) != len(normalized):
            raise RelayError(f"Extra intent root {root} has duplicate normalized extras")
        out[root] = normalized
    return out


def provides(name, fields):
    versions = [str(x).strip() for x in fields.get("metadata-version", [])]
    if len(versions) != 1 or versions[0] not in SUPPORTED_METADATA:
        raise RelayError(f"{name}: unsupported Metadata-Version for {PROFILE}")
    modern = versions[0] not in {"2.1", "2.2"}
    result = set()
    declarations = fields.get("provides-extra", [])
    if len(declarations) > MAX_DECLARATIONS:
        raise RelayError(f"{name}: too many Provides-Extra fields")
    for raw in declarations:
        raw = str(raw).strip()
        normalized = extra_name(raw)
        if modern and not CANONICAL_EXTRA.fullmatch(raw):
            raise RelayError(f"{name}: noncanonical modern Provides-Extra")
        if normalized in result:
            raise RelayError(f"{name}: ambiguous duplicate Provides-Extra")
        result.add(normalized)
    return result


VERSION_MARKERS = {"python_version", "python_full_version", "implementation_version"}
VERSION_OPS = {"==", "!=", "<", "<=", ">", ">=", "~="}


def compile_marker(name, tree, env):
    """Validate the un-normalized AST and compile a deliberately narrow profile."""
    if not isinstance(tree, list):
        raise RelayError(f"{name}: unsupported dependency marker structure")
    allowed = {*MARKER_VALUES.split(), "extra"}
    visited_nodes = 0

    def charge():
        nonlocal visited_nodes
        visited_nodes += 1
        if visited_nodes > MAX_MARKER_NODES:
            raise RelayError(f"{name}: dependency marker exceeds the node limit")

    def atom(node):
        if isinstance(node, list):
            return group(node)
        charge()
        if not isinstance(node, tuple) or len(node) != 3:
            raise RelayError(f"{name}: unsupported dependency marker structure")
        left, op, right = node
        kinds = type(left).__name__, type(right).__name__
        if type(op).__name__ != "Op" or kinds not in {("Variable", "Value"), ("Value", "Variable")}:
            raise RelayError(f"{name}: dependency marker must compare exactly one variable with one literal")
        variable, literal = (left, right) if kinds[0] == "Variable" else (right, left)
        key, value, operator = variable.value, literal.value, op.value
        if key not in allowed or key in {"platform_release", "platform_version"}:
            raise RelayError(f"{name}: unsupported dependency marker variable {key} in {PROFILE}")
        if key == "extra":
            if variable is not left or operator not in {"==", "!="}:
                raise RelayError(f"{name}: {PROFILE} supports only extra ==/!= a literal")
            normalized = extra_name(value) if value else ""
            return operator, normalized
        if key in VERSION_MARKERS:
            if variable is not left or operator not in VERSION_OPS:
                raise RelayError(f"{name}: unsupported version comparison for {key} in {PROFILE}")
            # Each comparison has exactly one operator and one literal. The
            # pinned backend's single Specifier rejects lists in this operand.
            from packaging.specifiers import Specifier
            try:
                return Specifier(operator + value).contains(Version(env[key]), prereleases=True)
            except ValueError as exc:
                raise RelayError(f"{name}: invalid version marker for {key} in {PROFILE}") from exc
        a, b = (env[key], value) if variable is left else (value, env[key])
        if operator == "==":
            return a == b
        if operator == "!=":
            return a != b
        if operator == "in":
            return a in b
        if operator == "not in":
            return a not in b
        raise RelayError(f"{name}: unsupported string comparison for {key} in {PROFILE}")

    def group(group_nodes):
        charge()
        if not group_nodes or not len(group_nodes) % 2:
            raise RelayError(f"{name}: unsupported dependency marker structure")
        # The parser uses flat Boolean chains with nested lists for grouping.
        # Represent OR groups of AND terms, and validate every arm up front.
        terms = [[atom(group_nodes[0])]]
        for offset in range(1, len(group_nodes), 2):
            charge()
            op, value = group_nodes[offset], group_nodes[offset + 1]
            if op == "and":
                terms[-1].append(atom(value))
            elif op == "or":
                terms.append([atom(value)])
            else:
                raise RelayError(f"{name}: unsupported dependency marker structure")
        return terms

    return group(tree), visited_nodes


def evaluates(tree, extra):
    def compare(value):
        if isinstance(value, bool):
            return value
        if isinstance(value, tuple):
            operator, name = value
            return (extra == name) if operator == "==" else (extra != name)
        return evaluates(value, extra)

    return any(all(compare(term) for term in terms) for terms in tree)


def audit_extras(metadata, installed, env, roots, version, problems):
    declarations = {}
    requirements = {}
    total_marker_nodes = 0
    package = Requirement.__module__.rsplit(".", 1)[0]
    try:
        # Same external or pip-vendored backend as Requirement. The normalized
        # public Marker may already have converted an operand's type.
        parse_raw = import_module(package + "._parser").parse_requirement
    except (AttributeError, ImportError) as exc:
        raise RelayError(f"Unsupported marker parser for {PROFILE}") from exc
    for name, fields in sorted(metadata.items()):
        declarations[name] = provides(name, fields)
        requires_python = fields.get("requires-python", [])
        if len(requires_python) > 1:
            raise RelayError(f"{name}: multiple Requires-Python fields")
        if requires_python and not SpecifierSet(str(requires_python[0])).contains(version, prereleases=True):
            problems.append(f"{name}: Requires-Python {requires_python[0]} excludes {version}")

        requirements[name] = rows = []
        for raw in fields.get("requires-dist", []):
            raw = str(raw)
            tree = parse_raw(raw).marker
            compiled, nodes = (None, 0) if tree is None else compile_marker(name, tree, env)
            total_marker_nodes += nodes
            if total_marker_nodes > MAX_TOTAL_MARKER_NODES:
                raise RelayError("Extra audit exceeds the aggregate marker node limit")
            req = Requirement(raw)
            if (tree is None) != (req.marker is None):
                raise RelayError(f"{name}: unsupported dependency marker parser behavior")
            rows.append((req, compiled, nodes + (len(raw.encode("utf-8")) + 63) // 64))

    queue = deque()
    visited = set()

    def enqueue(name, extra):
        if extra and extra not in declarations[name]:
            raise RelayError(f"{name}: requested extra {extra} is not declared")
        state = name, extra
        if state not in visited:
            if len(visited) >= MAX_CONTEXTS:
                raise RelayError("Extra dependency audit exceeds its activation limit")
            visited.add(state)
            queue.append(state)

    for name in sorted(installed):
        enqueue(name, "")
    for name in sorted(roots):
        for extra in sorted(roots[name]):
            enqueue(name, extra)

    active = set()
    work = 0
    while queue:
        name, extra = queue.popleft()
        for row, (req, compiled, evaluation_cost) in enumerate(requirements[name]):
            already_active = (name, row) in active
            work += 1 + (0 if already_active else evaluation_cost)
            if work > MAX_MARKER_WORK:
                raise RelayError("Extra dependency audit exceeds its scan or evaluation limit")
            if already_active:
                # The edge's effect does not depend on which context selected it.
                continue
            if compiled is not None and not evaluates(compiled, extra):
                continue
            active.add((name, row))
            dep = canonicalize_name(req.name)
            if dep not in installed:
                problems.append(f"{name}: missing required {req}")
            elif not req.specifier.contains(installed[dep], prereleases=True):
                problems.append(f"{name}: {req} is not satisfied by {dep}=={installed[dep]}")
            else:
                for requested in sorted(req.extras):
                    enqueue(dep, extra_name(requested))
    return len(active)
