import json
from pathlib import Path
import sys
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import api_breakcheck as api


class BoundLexingFastPathTests(TestCase):
    def parse(self, source, parser=api.bound_float_parser):
        return json.loads(source, object_pairs_hook=api.unique_json, parse_float=parser(source))

    def test_array_runs_preserve_following_literal_bound_order(self):
        doc = (
            '{"🚉":[1, 0.30, -7.5e-3, 4, 0.99, 3.10e3, '
            '"minimum", {"minimum":0.30000000000000001}], '
            '"maximum":0.30000000000000001, "ordinary":0.30000000000000001, '
            '"more":[0.5,7E2,{"maximum":-0.00000}]}'
        )
        got = self.parse(doc)
        want = self.parse(doc, api.legacy_bound_float_parser)
        self.assertEqual(json.dumps(got, ensure_ascii=False), json.dumps(want, ensure_ascii=False))
        self.assertEqual(got["🚉"][-1]["minimum"].token, "0.30000000000000001")
        self.assertEqual(got["maximum"].token, "0.30000000000000001")
        self.assertEqual(got["more"][-1]["maximum"].token, "-0.00000")
        self.assertIs(type(got["ordinary"]), float)
        self.assertIs(type(got["🚉"][1]), float)
        self.assertIsNot(got["🚉"][-1]["minimum"], got["maximum"])

    def test_escaped_keys_and_old_regex_engine_use_legacy(self):
        escaped = r'{"ma\u0078imum":0.30000000000000001, "ordinary": 0.3}'
        self.assertEqual(self.parse(escaped)["maximum"].token, "0.30000000000000001")
        with patch.object(api, "FAST_TOKEN", None):
            doc = '{"maximum":0.30000000000000001, "ordinary":0.3}'
            self.assertEqual(self.parse(doc)["maximum"].token, "0.30000000000000001")
            self.assertIs(type(self.parse(doc)["ordinary"]), float)

    def test_legacy_malformed_string_error_precedes_duplicate(self):
        for bad in ('"unterminated', '"raw\tbad"}'):
            with self.subTest(bad=bad):
                source = '{"maximum":1.10,"repeat":1,"repeat":2,"x-message":' + bad
                with self.assertRaises(json.JSONDecodeError) as expected:
                    self.parse(source, api.legacy_bound_float_parser)
                with self.assertRaises(json.JSONDecodeError) as actual:
                    self.parse(source)
                self.assertEqual((actual.exception.msg, actual.exception.pos),
                                 (expected.exception.msg, expected.exception.pos))

    def test_no_bound_keys_still_use_json_authority(self):
        with self.assertRaisesRegex(api.Unsupported, "duplicate JSON key"):
            self.parse('{"repeat":1,"repeat":2}')
        source = '{"repeat":1,"repeat":2,"x-message":"raw\tbad"}'
        with self.assertRaises(json.JSONDecodeError) as legacy:
            self.parse(source, api.legacy_bound_float_parser)
        with self.assertRaises(json.JSONDecodeError) as actual:
            self.parse(source)
        self.assertEqual((actual.exception.msg, actual.exception.pos),
                         (legacy.exception.msg, legacy.exception.pos))

    def test_runtime_gate_and_no_bound_early_return(self):
        if sys.version_info < (3, 11):
            self.assertIsNone(api.FAST_TOKEN)
        self.assertIs(api.bound_float_parser('{"x-noise":[1.0,-2.3e4]}'), api.finite_float)
