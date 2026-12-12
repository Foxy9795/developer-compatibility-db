import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
BASE = json.loads((EXAMPLES / "before.json").read_text(encoding="utf-8"))


class ReleaseGateTests(unittest.TestCase):
    def check(self, candidate, baseline=BASE):
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d) / "a.json", Path(d) / "b.json"
            for file, doc in ((a, baseline), (b, candidate)):
                file.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
            run = subprocess.run([sys.executable, "-B", str(ROOT / "api_breakcheck.py"),
                                  str(a), str(b), "--format", "json"],
                                 text=True, capture_output=True, check=False)
            self.assertEqual(run.stderr, "")
            return run.returncode, json.loads(run.stdout)

    def edit(self):
        doc = copy.deepcopy(BASE)
        return doc, doc["paths"]["/items"]["post"], doc["components"]["schemas"]["Item"]

    def test_examples(self):
        for file, status in (("additive", 0), ("breaking", 1)):
            with self.subTest(file=file):
                code, r = self.check((EXAMPLES / (file + ".json")).read_text(encoding="utf-8"))
                self.assertEqual(code, status)
                self.assertEqual(r["status"], "blocked" if status else "pass")
                if status:
                    self.assertEqual({d["rule"] for d in r["issues"]},
                                     {"request-schema", "parameter-required", "body-required", "response-schema"})

    def test_identity_and_description(self):
        doc, op, shape = self.edit()
        op["summary"] = "New description"
        shape["description"] = "More detail"
        self.assertEqual(self.check(doc)[0], 0)

    def test_removed_operation(self):
        doc, _, _ = self.edit()
        del doc["paths"]["/items"]
        self.assertEqual(self.check(doc)[1]["issues"][0]["rule"], "operation-removed")

    def test_request_response_enum_direction(self):
        doc, op, shape = self.edit()
        op["parameters"][0]["schema"]["enum"].append("north")
        shape["properties"]["state"]["enum"] = ["ready"]
        self.assertEqual(self.check(doc)[0], 0)
        shape["properties"]["state"]["enum"].append("unknown")
        self.assertEqual(self.check(doc)[1]["issues"][0]["rule"], "response-schema")

    def test_numeric_enums_compare_exact_mathematical_values(self):
        def spec(request_values, response_values):
            schema = lambda key: {"type": "number", "enum": [key]}
            doc = {"openapi": "3.0.3", "info": {"title": "precision", "version": "1"},
                   "paths": {"/widget": {"post": {
                       "requestBody": {"required": True, "content": {
                           "application/json": {"schema": schema("REQUEST")}}},
                       "responses": {"200": {"description": "saved", "content": {
                           "application/json": {"schema": {"type": "object",
                               "properties": {"reading": schema("RESPONSE")}}}}}}
                   }}}}
            return (json.dumps(doc).replace('"REQUEST"', request_values)
                    .replace('"RESPONSE"', response_values))

        baseline = spec("0.1", "0.1")
        code, report = self.check(spec("0.10000000000000001", "0.10000000000000001"), baseline)
        self.assertEqual(code, 1)
        self.assertEqual({i["rule"] for i in report["issues"]},
                         {"request-schema", "response-schema"})
        self.assertTrue(all(i["severity"] == "breaking" for i in report["issues"]))

        for old, new in (("0.1", "1e-1"), ("1", "1.0"), ("1", "1e0"), ("-0.0", "0e0"),
                         ("-12.00", "-1.2e1"), ("9007199254740993", "9007199254740993.0")):
            with self.subTest(old=old, new=new):
                self.assertEqual(self.check(spec(new, new), spec(old, old))[0], 0)

        # The values are close enough for binary float to collapse them, but
        # must remain distinct rather than being rejected as duplicate inputs.
        self.assertEqual(self.check(
            spec("0.1, 0.10000000000000001", "0.1"), baseline)[0], 0)
        self.assertEqual(self.check(spec("1, 1e0", "0.1"), baseline)[0], 2)
        self.assertEqual(self.check(spec("[0.1]", "0.1"), baseline)[0], 2)

        # Escaped member names and enum-looking strings must not confuse the
        # token scanner or cause it to select the wrong float.
        escaped = spec("0.10000000000000001", "0.1").replace(
            '"enum"', r'"\u0065num"').replace('"precision"', r'"enum: [9.2, 4e1]"')
        code, report = self.check(escaped, baseline)
        self.assertEqual(code, 1)
        self.assertEqual({i["rule"] for i in report["issues"]}, {"request-schema"})

        # With type omitted, distinct JSON primitive kinds may coexist.
        mixed = spec("true, 1.0", "0.1").replace('"type": "number", ', '', 1)
        mixed_baseline = spec("true, 1", "0.1").replace('"type": "number", ', '', 1)
        self.assertEqual(self.check(mixed, mixed_baseline)[0], 0)

    def test_security_and_extra_status_block_for_review(self):
        doc, op, _ = self.edit()
        doc["security"] = [{"bearer": []}]
        doc["components"]["securitySchemes"] = {"bearer": {"type": "http", "scheme": "bearer"}}
        op["responses"]["202"] = {"description": "Queued"}
        code, r = self.check(doc)
        self.assertEqual(code, 1)
        self.assertEqual({d["rule"] for d in r["issues"]},
                         {"security-definition-changed", "security-changed", "response-added"})
        self.assertTrue(all(d["severity"] == "review" for d in r["issues"]))

    def test_inherited_parameter_overridden(self):
        doc, _, _ = self.edit()
        doc["paths"]["/items"]["parameters"] = [
            {"in": "query", "name": "region", "required": True, "schema": {"type": "string"}}]
        self.assertEqual(self.check(doc)[0], 0)

    def test_header_names_ignore_case(self):
        left, old, _ = self.edit()
        right, new, _ = self.edit()
        old["parameters"].append({"name": "X-Trace", "in": "header", "schema": {"type": "string"}})
        new["parameters"].append({"name": "x-trace", "in": "header", "schema": {"type": "string"},
                                  "style": "simple", "explode": False})
        self.assertEqual(self.check(right, left)[0], 0)

    def test_unsupported_ref_composition_and_duplicate_key(self):
        for spec in ({"$ref": "https://example.invalid/schema.json"},
                     {"$ref": "#/components/schemas/Item"},
                     {"oneOf": [{"type": "integer"}, {"type": "string"}]}):
            doc, _, shape = self.edit()
            shape["properties"]["id"] = spec
            self.assertEqual(self.check(doc)[0], 2)
        self.assertEqual(self.check('{"openapi":"3.0.3","paths":{},"paths":{}}')[0], 2)
        self.assertEqual(self.check('{"openapi":"3.0.3","paths":{},"x-number":2e999}')[0], 2)

    def test_bounds_and_input_defaults(self):
        doc, op, _ = self.edit()
        schema = op["requestBody"]["content"]["application/json"]["schema"]["properties"]["name"]
        schema.update(minLength=2, default="fake")
        self.assertEqual({d["rule"] for d in self.check(doc)[1]["issues"]},
                         {"request-default-changed", "request-schema"})

    def test_nested_optional_output_property_removal(self):
        left, _, a = self.edit()
        right, _, b = self.edit()
        a["properties"]["children"] = {"type": "array", "items": {"type": "object",
            "properties": {"label": {"type": "string"}}, "additionalProperties": False}}
        b["properties"]["children"] = {"type": "array", "items": {"type": "object",
            "properties": {}, "additionalProperties": False}}
        code, r = self.check(right, left)
        self.assertEqual(code, 1)
        self.assertIn("items: declared property 'label' disappeared", r["issues"][0]["detail"])


if __name__ == "__main__":
    unittest.main()
