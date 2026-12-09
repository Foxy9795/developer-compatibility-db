"""Offline OpenAPI 3.0 JSON release gate. See README for coverage."""
import argparse
import json
import math
import re
from array import array
from pathlib import Path

from release_evidence import apply_policy, evidence, render, sha256

METHODS = set("get put post delete options head patch trace".split())
TYPES = set("boolean integer number string array object".split())
ANNOTATIONS = set("title description default example externalDocs deprecated".split())
LOWER = ("minimum", "minLength", "minItems", "minProperties")
UPPER = ("maximum", "maxLength", "maxItems", "maxProperties")
SCHEMA = set(LOWER + UPPER) | set("type format nullable enum required properties items additionalProperties uniqueItems".split()) | ANNOTATIONS


class Unsupported(ValueError):
    pass


def as_dict(value, loc):
    if not isinstance(value, dict):
        raise Unsupported(f"{loc}: expected an object")
    return value


def as_list(value, loc):
    if not isinstance(value, list):
        raise Unsupported(f"{loc}: expected an array")
    return value


def boolean(obj, key, loc, default=False):
    value = obj.get(key, default)
    if type(value) is not bool:
        raise Unsupported(f"{loc}: {key} must be boolean")
    return value


def fields(obj, allowed, loc):
    unknown = [key for key in obj if key not in allowed and not key.startswith("x-")]
    if unknown:
        raise Unsupported(f"{loc}: unsupported field(s): {', '.join(sorted(unknown))}")


def unique_json(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Unsupported(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def invalid_constant(value):
    raise Unsupported(f"not a JSON number: {value}")


class JsonFloat(float):
    """Retain the source token without affecting ordinary float serialization."""
    __slots__ = ("token",)

    def __new__(cls, rounded, token):
        number = super().__new__(cls, rounded)
        number.token = token
        return number


def finite_float(value):
    result = float(value)
    if not math.isfinite(result):
        raise Unsupported("number outside supported finite range")
    return result


RAW_TOKEN = re.compile(r'"|-?(?:0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?')
BOUND_COLON = re.compile(r"[ \r\n\t]*:[ \r\n\t]*")


def legacy_bound_float_parser(source):
    """Find float ordinals for direct bound members, skipping JSON strings."""
    if not any(marker in source for marker in ('"minimum"', '"maximum"', "\\u00")):
        return finite_float
    cursor = ordinal = 0
    bound_start = -1
    selected = array("I")
    while match := RAW_TOKEN.search(source, cursor):
        if match[0] == '"':
            key, cursor = json.decoder.scanstring(source, match.end(), True)
            colon = BOUND_COLON.match(source, cursor) if key in {"minimum", "maximum"} else None
            bound_start = colon.end() if colon else -1
        else:
            if match[1] or match[2]:
                if match.start() == bound_start:
                    selected.append(ordinal)
                ordinal += 1
            cursor = match.end()

    if not selected:
        return finite_float
    pending = iter(selected)
    next_bound = next(pending, -1)
    seen = 0

    def parse(value):
        nonlocal seen, next_bound
        result = finite_float(value)
        if seen == next_bound:
            next_bound = next(pending, -1)
            result = JsonFloat(result, value)
        seen += 1
        return result

    return parse


_FAST_INTEGER = r"-?(?:0|[1-9][0-9]*+)"
_FAST_EXPONENT = r"[eE][+-]?[0-9]++"
_FAST_FLOAT = rf"{_FAST_INTEGER}(?:\.[0-9]++(?:{_FAST_EXPONENT})?|{_FAST_EXPONENT})"
try:
    FAST_TOKEN = re.compile(
        rf'"(?:minimum|maximum)"[ \r\n\t]*+:[ \r\n\t]*+(?P<bound>{_FAST_FLOAT})'
        rf'|\[[ \r\n\t]*+{_FAST_FLOAT}(?P<run>(?:[ \r\n\t]*+,[ \r\n\t]*+{_FAST_FLOAT})++)'
        rf'|"[^"\x00-\x1f]*+"|(?P<bad_string>")|(?P<ordinary>{_FAST_FLOAT})|{_FAST_INTEGER}'
    )
except re.error:  # Possessive repetitions are available from Python 3.11.
    FAST_TOKEN = None


def bound_float_parser(source):
    """Use positional fast-path tokens only on the simple unescaped grammar."""
    if FAST_TOKEN is None or "\\" in source:
        return legacy_bound_float_parser(source)
    if '"minimum"' not in source and '"maximum"' not in source:
        return finite_float
    selected = array("I")
    ordinal = 0
    for token in FAST_TOKEN.finditer(source):
        if token.lastgroup == "bound":
            selected.append(ordinal)
            ordinal += 1
        elif token.lastgroup == "run":
            ordinal += 1 + source.count(",", token.start("run"), token.end("run"))
        elif token.lastgroup == "ordinary":
            ordinal += 1
        elif token.lastgroup == "bad_string":
            # R2's eager lexer reports bad strings before json.loads sees any
            # other error. Ask that same decoder at the exact first bad quote.
            json.decoder.scanstring(source, token.end(), True)
            return legacy_bound_float_parser(source)  # defensive fallback
    if not selected:
        return finite_float
    pending = iter(selected)
    seen, next_bound = 0, next(pending)

    def parse(value):
        nonlocal seen, next_bound
        result = finite_float(value)
        if seen == next_bound:
            next_bound = next(pending, -1)
            result = JsonFloat(result, value)
        seen += 1
        return result

    return parse


def add_short_offset(digits, offset):
    """Adjust an unsigned decimal exponent by a small integer."""
    if len(digits) <= 9:
        return str(int(digits) + offset)
    prefix, tail = digits[:-9], int(digits[-9:]) + offset
    # The document is capped at 8 MiB, so at most one carry/borrow.
    if tail < 0:
        before = prefix.rstrip("0")
        prefix = before[:-1] + str(int(before[-1]) - 1) + "9" * (len(prefix) - len(before))
        tail += 1_000_000_000
    elif tail >= 1_000_000_000:
        before = prefix.rstrip("9")
        prefix = (before[:-1] + str(int(before[-1]) + 1) if before else "1") + "0" * (len(prefix) - len(before))
        tail -= 1_000_000_000
    return (prefix + f"{tail:09d}").lstrip("0") or "0"


def exact_bound(value):
    """Represent a bound exactly without allocating a giant exponent integer."""
    token = value.token if type(value) is JsonFloat else str(value)
    negative = token.startswith("-")
    number = token[1:] if negative else token
    mantissa, _, exponent = number.lower().partition("e")
    integer, _, fraction = mantissa.partition(".")
    digits = (integer + fraction).lstrip("0")
    if not digits:
        return (1, "0", "")
    # Value has magnitude 0.<significant digits> times 10**order.
    offset = len(digits) - len(fraction)
    exp_digits = exponent.lstrip("+-").lstrip("0") or "0"
    exp_negative = exponent.startswith("-")
    order = add_short_offset(exp_digits, -offset if exp_negative else offset)
    if exp_negative:
        order = order[1:] if order.startswith("-") else "-" + order
    return (0 if negative else 2, order, digits.rstrip("0"))


def bound_less(left, right):
    if left[0] != right[0]:
        return left[0] < right[0]
    if left[0] == 1:
        return False

    def order_key(value):
        digits = value.lstrip("-").lstrip("0")
        if not digits:
            return (0, 0, "")
        if value.startswith("-"):
            # Reverse digits as well as length for a negative decimal order.
            return (-1, -len(digits), digits.translate(str.maketrans("0123456789", "9876543210")))
        return (1, len(digits), digits)

    lkey, rkey = (order_key(left[1]), left[2]), (order_key(right[1]), right[2])
    return lkey > rkey if left[0] == 0 else lkey < rkey


def enum_keys(value, loc):
    result = set()
    for elem in as_list(value, loc):
        if type(elem) in (list, dict):
            raise Unsupported(f"{loc}: complex enum values are unsupported")
        if type(elem) in (int, float, JsonFloat):
            elem = ("number", elem)
        else:
            elem = (type(elem).__name__, elem)
        if elem in result:
            raise Unsupported(f"{loc}: duplicate enum value")
        result.add(elem)
    if not result:
        raise Unsupported(f"{loc}: empty enum")
    return result


class Document:
    def __init__(self, root):
        self.root = as_dict(root, "document")
        v = root.get("openapi")
        if not isinstance(v, str) or not re.fullmatch(r"3\.0\.\d+", v):
            raise Unsupported("only OpenAPI 3.0.x JSON is supported")
        fields(root, {"openapi", "info", "servers", "paths", "components", "security",
                      "tags", "externalDocs"}, "document")
        self.security_schemes = as_dict(root.get("components", {}), "components").get("securitySchemes", {})
        self.operations = {}
        paths = as_dict(root.get("paths"), "paths")
        for path, item in paths.items():
            if path.startswith("x-"):
                continue
            if not path.startswith("/"):
                raise Unsupported(f"{path!r}: invalid route")
            item, trail = self.resolve(item, path, ())
            fields(item, METHODS | {"summary", "description", "parameters", "servers"}, path)
            inherited = self.parameters(item.get("parameters", []), path, trail)
            for method in sorted(METHODS & item.keys()):
                loc = f"{method.upper()} {path}"
                op = as_dict(item[method], loc)
                fields(op, {"tags", "summary", "description", "externalDocs", "operationId",
                            "parameters", "requestBody", "responses", "deprecated", "security",
                            "servers"}, loc)
                params = inherited | self.parameters(op.get("parameters", []), loc, trail)
                actual = {name for where, name in params if where == "path"}
                if actual != set(re.findall(r"\{([^{}]+)\}", path)):
                    raise Unsupported(f"{loc}: missing or unmatched path parameter")
                response = as_dict(op.get("responses"), loc + " responses")
                statuses = {}
                for code, value in response.items():
                    if code.startswith("x-"):
                        continue
                    if not (code == "default" or re.fullmatch(r"[1-5](?:\d\d|XX)", code)):
                        raise Unsupported(f"{loc}: invalid response selector {code!r}")
                    label = f"{loc} response {code}"
                    obj, refs = self.resolve(value, label, trail)
                    fields(obj, {"description", "content", "headers"}, label)
                    statuses[code] = {
                        "content": self.content(obj.get("content", {}), label, refs),
                        "headers": self.headers(obj.get("headers", {}), label, refs),
                    }
                if not statuses:
                    raise Unsupported(f"{loc}: at least one response is required")
                body = None
                if "requestBody" in op:
                    label = loc + " request body"
                    obj, refs = self.resolve(op["requestBody"], label, trail)
                    fields(obj, {"description", "content", "required"}, label)
                    body = (boolean(obj, "required", label), self.content(obj.get("content"), label, refs))
                    if not body[1]:
                        raise Unsupported(f"{loc}: empty request body content")
                self.operations[loc] = {
                    "parameters": params, "body": body, "responses": statuses,
                    "security": op.get("security", root.get("security", [])),
                    "servers": op.get("servers", item.get("servers", root.get("servers", []))),
                    "id": op.get("operationId"),
                }

    def resolve(self, obj, loc, trail):
        obj = as_dict(obj, loc)
        while "$ref" in obj:
            ref = obj["$ref"]
            if len(obj) != 1:
                raise Unsupported(f"{loc}: reference has siblings")
            if not isinstance(ref, str) or not ref.startswith("#/") or "%" in ref:
                raise Unsupported(f"{loc}: only local unencoded JSON pointer references are supported")
            if ref in trail or len(trail) >= 32:
                raise Unsupported(f"{loc}: cyclic or deeply chained reference")
            trail += (ref,)
            obj = self.root
            for token in ref[2:].split("/"):
                token = token.replace("~1", "/").replace("~0", "~")
                if not isinstance(obj, dict) or token not in obj:
                    raise Unsupported(f"{loc}: unresolved reference")
                obj = obj[token]
            obj = as_dict(obj, loc)
        return obj, trail

    def parameters(self, values, loc, trail):
        result = {}
        for raw in as_list(values, loc + " parameters"):
            obj, refs = self.resolve(raw, loc + " parameter", trail)
            fields(obj, {"name", "in", "description", "required", "deprecated", "style",
                         "explode", "allowReserved", "allowEmptyValue", "schema", "example",
                         "examples"}, loc + " parameter")
            where, name = obj.get("in"), obj.get("name")
            if not isinstance(where, str) or where not in {"query", "header", "path", "cookie"} or not isinstance(name, str) or not name:
                raise Unsupported(f"{loc}: invalid parameter name or location")
            if where == "header":
                name = name.lower()
                if name in {"accept", "content-type", "authorization"}:
                    continue
            key = (where, name)
            label = f"{loc} {where} parameter {name}"
            if key in result:
                raise Unsupported(f"{label}: duplicate parameter")
            required = boolean(obj, "required", label)
            if where == "path" and not required:
                raise Unsupported(f"{label}: path parameters must be required")
            style = obj.get("style", "form" if where in {"query", "cookie"} else "simple")
            if not isinstance(style, str):
                raise Unsupported(f"{label}: invalid parameter style")
            result[key] = (required, (style, boolean(obj, "explode", label, style == "form"),
                                     boolean(obj, "allowReserved", label),
                                     boolean(obj, "allowEmptyValue", label)),
                           self.schema(obj.get("schema"), label, refs))
        return result

    def headers(self, value, loc, trail):
        result = {}
        for name, raw in as_dict(value, loc + " headers").items():
            if name.startswith("x-") and not isinstance(raw, dict):
                continue
            if not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", name):
                raise Unsupported(f"{loc}: invalid response header field name")
            name = name.lower()
            if name == "content-type":
                continue  # The response content map describes Content-Type.
            label = f"{loc} header {name}"
            if name in result:
                raise Unsupported(f"{label}: duplicate header after case folding")
            obj, refs = self.resolve(raw, label, trail)
            fields(obj, {"description", "required", "deprecated", "style", "explode",
                         "schema", "example", "examples"}, label)
            if obj.get("style", "simple") != "simple":
                raise Unsupported(f"{label}: only simple response header style is supported")
            result[name] = (boolean(obj, "required", label), boolean(obj, "explode", label),
                            self.schema(obj.get("schema"), label, refs))
        return result

    def content(self, value, loc, trail):
        result = {}
        for mime, raw in as_dict(value, loc + " content").items():
            if mime.startswith("x-"):
                continue
            if not re.fullmatch(r"[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+", mime):
                raise Unsupported(f"{loc}: media ranges/parameters are unsupported")
            mime = mime.lower()
            if mime in result:
                raise Unsupported(f"{loc}: duplicate media type after normalization")
            obj = as_dict(raw, loc + " " + mime)
            fields(obj, {"schema", "example", "examples"}, loc + " " + mime)
            result[mime] = self.schema(obj.get("schema", {}), loc + " " + mime, trail)
        return result

    def schema(self, raw, loc, trail):
        # Validate the analyzed subset before comparing. No instance validation.
        obj, trail = self.resolve(raw, loc, trail)
        fields(obj, SCHEMA, loc)
        result = {k: obj[k] for k in SCHEMA - ANNOTATIONS if k in obj}
        kind = result.get("type")
        if "type" in result and (not isinstance(kind, str) or kind not in TYPES):
            raise Unsupported(f"{loc}: unsupported schema type")
        if "format" in obj and not isinstance(obj["format"], str):
            raise Unsupported(f"{loc}: format must be a string")
        for key in ("nullable", "uniqueItems"):
            if key in obj:
                result[key] = boolean(obj, key, loc)
        if "default" in obj:
            result["default"] = json.dumps(obj["default"], sort_keys=True)
        if "enum" in obj:
            result["enum"] = enum_keys(obj["enum"], loc)
        for key in LOWER + UPPER:
            if key not in obj:
                continue
            value = obj[key]
            expected = {"Length": "string", "Items": "array", "Properties": "object"}
            if key in {"minimum", "maximum"}:
                if kind not in {"integer", "number"} or type(value) not in (int, float, JsonFloat):
                    raise Unsupported(f"{loc}: invalid {key}")
                result[key] = exact_bound(value)
            elif kind != expected[key[3:]] or type(value) is not int or value < 0:
                raise Unsupported(f"{loc}: invalid {key}")
        if result.get("nullable") and kind is None:
            raise Unsupported(f"{loc}: nullable requires explicit type")
        if "uniqueItems" in obj and kind != "array":
            raise Unsupported(f"{loc}: uniqueItems requires an array")
        if kind == "array" or "items" in obj:
            if kind != "array":
                raise Unsupported(f"{loc}: items require explicit array type")
            result["items"] = self.schema(obj.get("items"), loc + " items", trail)
        if {"required", "properties", "additionalProperties"} & obj.keys():
            if kind != "object":
                raise Unsupported(f"{loc}: properties require explicit object type")
        if kind == "object":
            properties = as_dict(obj.get("properties", {}), loc + " properties")
            result["properties"] = {k: self.schema(v, loc + " property " + repr(k), trail)
                                    for k, v in properties.items()}
            req = as_list(obj.get("required", []), loc + " required")
            if any(not isinstance(k, str) for k in req) or len(set(req)) != len(req) or set(req) - properties.keys():
                raise Unsupported(f"{loc}: required must contain unique declared properties")
            result["required"] = set(req)
            result["additionalProperties"] = boolean(obj, "additionalProperties", loc, True)
        return result


def accepts(permitted, offered):
    """The two schemas are compared directionally: offered must fit permitted."""
    result = []
    def add(message):
        result.append(message)
    pk, ok = permitted.get("type"), offered.get("type")
    if pk is not None and pk != ok and not (pk == "number" and ok == "integer"):
        add(f"type {ok or 'unconstrained'} is not guaranteed to fit {pk}")
    if pk is not None and not permitted.get("nullable", False) and offered.get("nullable", False):
        add("null is possible where it was not accepted")
    if permitted.get("format") != offered.get("format") and permitted.get("format") is not None:
        add("format constraint is no longer guaranteed")
    p_enum, o_enum = permitted.get("enum"), offered.get("enum")
    if p_enum is not None and (o_enum is None or not o_enum <= p_enum):
        add("enum can include values not previously accepted")
    for key in LOWER + UPPER:
        if key not in permitted:
            continue
        if key not in offered:
            narrowed = True
        elif key == "minimum":
            narrowed = bound_less(offered[key], permitted[key])
        elif key == "maximum":
            narrowed = bound_less(permitted[key], offered[key])
        elif key in LOWER:
            narrowed = offered[key] < permitted[key]
        else:
            narrowed = offered[key] > permitted[key]
        if narrowed:
            add(f"{key} constraint is no longer guaranteed")
    if permitted.get("uniqueItems") and not offered.get("uniqueItems"):
        add("uniqueItems constraint is no longer guaranteed")
    if "items" in permitted and "items" in offered:
        result.extend(f"items: {x}" for x in accepts(permitted["items"], offered["items"]))
    if pk == "object" and ok == "object":
        pp, op = permitted["properties"], offered["properties"]
        for key in sorted(permitted["required"] - offered["required"]):
            add(f"required property {key!r} is not guaranteed")
        if not permitted["additionalProperties"]:
            if offered["additionalProperties"]:
                add("additional properties now possible where not accepted")
            for key in sorted(op.keys() - pp.keys()):
                add(f"undeclared property {key!r} now possible where not accepted")
        for key in sorted(pp.keys() - op.keys()):
            if offered["additionalProperties"] and pp[key]:
                add(f"constraints on property {key!r} are not guaranteed")
        for key in sorted(pp.keys() & op.keys()):
            result.extend(f"property {key!r}: {x}" for x in accepts(pp[key], op[key]))
    return result


def default_changes(before, after):
    if before.get("default") != after.get("default"):
        yield "request schema default changed; check omitted inputs"
    left, right = before.get("properties", {}), after.get("properties", {})
    for key in sorted(left.keys() & right.keys()):
        yield from (f"property {key!r}: {d}" for d in default_changes(left[key], right[key]))
    if "items" in before and "items" in after:
        yield from (f"items: {d}" for d in default_changes(before["items"], after["items"]))


def property_losses(before, after):
    left, right = before.get("properties", {}), after.get("properties", {})
    for key in sorted(left.keys() - right.keys()):
        yield f"declared property {key!r} disappeared"
    for key in sorted(left.keys() & right.keys()):
        yield from (f"property {key!r}: {d}" for d in property_losses(left[key], right[key]))
    if "items" in before and "items" in after:
        yield from (f"items: {d}" for d in property_losses(before["items"], after["items"]))


def compare(old, new):
    issues = []
    def report(loc, rule, detail, severity="breaking"):
        issues.append(dict(location=loc, rule=rule, detail=detail, severity=severity))
    if old.security_schemes != new.security_schemes:
        report("document", "security-definition-changed", "security scheme definitions changed", "review")
    for loc, before in sorted(old.operations.items()):
        if loc not in new.operations:
            report(loc, "operation-removed", "operation was removed")
            continue
        after = new.operations[loc]
        for key in ("security", "servers", "id"):
            if before[key] != after[key]:
                report(loc, key + "-changed", f"{key} changed; review client impact", "review")
        op, np = before["parameters"], after["parameters"]
        for where, name in sorted(op.keys() | np.keys()):
            key = where, name
            label = f"{loc} {where} parameter {name}"
            if key not in np:
                report(label, "parameter-removed", "documented parameter was removed; check prior callers", "review")
            elif key not in op:
                if np[key][0]:
                    report(label, "parameter-required", "new required parameter")
            else:
                if np[key][0] and not op[key][0]:
                    report(label, "parameter-required", "optional parameter is now required")
                if op[key][1] != np[key][1]:
                    report(label, "parameter-serialization", "parameter serialization changed")
                for detail in default_changes(op[key][2], np[key][2]):
                    report(label, "request-default-changed", detail, "review")
                for detail in accepts(np[key][2], op[key][2]):
                    report(label, "request-schema", detail)
        ob, nb = before["body"], after["body"]
        if nb and nb[0] and (not ob or not ob[0]):
            report(loc, "body-required", "request body is now required")
        if ob:
            old_mimes = ob[1]
            new_mimes = nb[1] if nb else {}
            for mime, schema in sorted(old_mimes.items()):
                label = f"{loc} request {mime}"
                if mime not in new_mimes:
                    report(label, "request-media-removed", "previously supported request media type was removed")
                else:
                    for detail in default_changes(schema, new_mimes[mime]):
                        report(label, "request-default-changed", detail, "review")
                    for detail in accepts(new_mimes[mime], schema):
                        report(label, "request-schema", detail)
        for code in sorted(before["responses"].keys() | after["responses"].keys()):
            label = f"{loc} response {code}"
            if code not in after["responses"]:
                report(label, "response-removed", "documented response status was removed; check client expectations", "review")
                continue
            if code not in before["responses"]:
                report(label, "response-added", "new response status; clients may not handle it", "review")
                continue
        for old_key, new_key, codes in selector_pairs(before["responses"], after["responses"]):
            label = (f"{loc} response {old_key}" if old_key == new_key else
                     f"{loc} response {codes} ({old_key} to {new_key})")
            compare_response(before["responses"][old_key], after["responses"][new_key], label, report)
    return issues


def selector_pairs(before, after):
    """Compare by effective HTTP code, collapsing identical selector pairs."""
    def resolve(responses, code):
        for candidate in (str(code), f"{code // 100}XX", "default"):
            if candidate in responses:
                return candidate
        return None

    groups = {}
    for code in range(100, 600):
        pair = resolve(before, code), resolve(after, code)
        if None not in pair:
            groups.setdefault(pair, []).append(code)
    for (old, new), numbers in sorted(groups.items()):
        intervals = []
        first = last = numbers[0]
        for n in numbers[1:]:
            if n == last + 1:
                last = n
            else:
                intervals.append(str(first) if first == last else f"{first}-{last}")
                first = last = n
        intervals.append(str(first) if first == last else f"{first}-{last}")
        yield old, new, ",".join(intervals)


def compare_response(before, after, label, report):
    om, nm = before["content"], after["content"]
    for mime in sorted(om.keys() | nm.keys()):
        location = f"{label} {mime}"
        if mime not in nm:
            report(location, "response-media-removed", "documented response media type was removed")
        elif mime not in om:
            report(location, "response-media-added", "new response media type; review content negotiation", "review")
        else:
            for detail in accepts(om[mime], nm[mime]):
                report(location, "response-schema", detail)
            for detail in property_losses(om[mime], nm[mime]):
                report(location, "response-property-removed", detail, "review")
    old_headers, new_headers = before["headers"], after["headers"]
    for name in sorted(old_headers):
        required, explode, schema = old_headers[name]
        location = f"{label} header {name}"
        if name not in new_headers:
            report(location, "response-header-removed", "documented response header was removed",
                   "breaking" if required else "review")
            continue
        new_required, new_explode, new_schema = new_headers[name]
        if required and not new_required:
            report(location, "response-header-optional", "previously required header is now optional")
        if explode != new_explode:
            report(location, "response-header-serialization", "response header serialization changed", "review")
        for detail in accepts(schema, new_schema):
            report(location, "response-header-schema", detail)


def read(label, path):
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            raise Unsupported("document exceeds 8 MiB")
        source = raw.decode("utf-8-sig")
        root = json.loads(source, object_pairs_hook=unique_json,
                          parse_constant=invalid_constant, parse_float=bound_float_parser(source))
        return Document(root), sha256(raw)
    except (OSError, ValueError, RecursionError) as exc:
        raise Unsupported(f"{label}: {exc}") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", help="previously published local OpenAPI JSON")
    parser.add_argument("candidate", help="candidate local OpenAPI JSON")
    parser.add_argument("--format", choices=("text", "json", "markdown"), default="text")
    parser.add_argument("--policy", help="local reviewed approval file bound to exact spec hashes")
    args = parser.parse_args()
    try:
        baseline, baseline_hash = read("baseline", args.baseline)
        candidate, candidate_hash = read("candidate", args.candidate)
        report = evidence(compare(baseline, candidate), baseline_hash, candidate_hash)
        if args.policy:
            apply_policy(report, args.policy, unique_json)
    except (ValueError, OSError, RecursionError) as exc:
        report = {"report_version": 1, "status": "unsupported", "error": str(exc), "issues": []}
    print(render(report, args.format))
    return {"pass": 0, "blocked": 1, "unsupported": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
