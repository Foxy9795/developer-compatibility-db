import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'api-breakcheck'
sys.path.insert(0, str(TOOL))
from api_breakcheck import Document, exact_float_parser, unique_json

CLI = TOOL / 'api_breakcheck.py'


class ExactBounds(unittest.TestCase):
    def run_pair(self, old, new, bound='maximum', side='request',
                 old_type='number', new_type=None):
        def doc(value, kind):
            schema = {'type': kind, bound: 'REPLACE_NUMBER'}
            operation = {'responses': {'204': {'description': 'blank'}}}
            content = {'application/json': {'schema': schema}}
            if side == 'request':
                operation['requestBody'] = {'content': content, 'required': True}
            else:
                operation['responses']['204']['content'] = content
            return json.dumps({'openapi': '3.0.3',
                               'info': {'title': 'Synthetic test', 'version': '1'},
                               'paths': {'/values': {'post': operation}}}
                              ).replace('"REPLACE_NUMBER"', value).encode()
        with TemporaryDirectory() as path:
            root = Path(path)
            baseline, candidate = root/'old.json', root/'new.json'
            baseline.write_bytes(doc(old, old_type))
            candidate.write_bytes(doc(new, new_type or old_type))
            proc = subprocess.run([sys.executable, '-B', str(CLI), str(baseline), str(candidate), '--format', 'json'],
                                  capture_output=True, check=False, text=True)
            result = json.loads(proc.stdout)
            if proc.returncode != 2:
                for name, p in (('baseline_sha256', baseline), ('candidate_sha256', candidate)):
                    self.assertEqual(result[name], hashlib.sha256(p.read_bytes()).hexdigest())
            return proc.returncode

    def test_exact_direction_and_legacy_overflow(self):
        for old, new, bound, side, code in (
            ('0.30000000000000001', '0.3', 'maximum', 'request', 1),
            ('-0.30000000000000001', '-0.3', 'maximum', 'request', 0),
            ('0.3', '0.30000000000000001', 'minimum', 'request', 1),
            ('0.3', '3e-1', 'maximum', 'request', 0),
            ('0.3', '0.30000000000000001', 'maximum', 'response', 1),
            ('0.30000000000000001', '0.3', 'minimum', 'response', 1),
            ('9007199254740993', '9007199254740992.0', 'maximum', 'request', 1),
            ('-0e-10000000000000000000', '0', 'maximum', 'request', 0),
            ('2e999', '1', 'maximum', 'request', 2),
            ('true', '1', 'maximum', 'request', 2),
        ):
            with self.subTest(old=old, new=new, bound=bound, side=side):
                self.assertEqual(self.run_pair(old, new, bound, side), code)

    def test_integer_bounds_compare_admitted_integers(self):
        for old, new, bound, side, code in (
            ('1.00000000000000002', '1.00000000000000001', 'maximum', 'request', 0),
            ('0.99999999999999998', '0.99999999999999999', 'minimum', 'request', 0),
            ('-0.1', '-0.9', 'maximum', 'request', 0),
            ('-1.8', '-1.1', 'minimum', 'request', 0),
            ('1.00000000000000001', '0.99999999999999999', 'maximum', 'request', 1),
            ('0.99999999999999999', '1.00000000000000001', 'minimum', 'request', 1),
            ('-1e-10000000000000000000', '0', 'maximum', 'response', 1),
            ('1e-10000000000000000000', '0', 'minimum', 'response', 1),
            ('0', '-1e-10000000000000000000', 'minimum', 'response', 0),
            ('0', '1e-10000000000000000000', 'maximum', 'response', 0),
            ('-9999999999.9', '-10000000000', 'maximum', 'request', 0),
        ):
            with self.subTest(old=old, new=new, bound=bound, side=side):
                self.assertEqual(self.run_pair(old, new, bound, side, 'integer'), code)

    def test_mixed_numeric_types_respect_offered_domain(self):
        # For a newly offered integer response, apply both bounds on integers.
        self.assertEqual(self.run_pair('1.8', '1.9', 'maximum', 'response',
                                       'number', 'integer'), 0)
        self.assertEqual(self.run_pair('1.8', '2.0', 'maximum', 'response',
                                       'number', 'integer'), 1)
        # A newly offered number response still violates the old integer type.
        self.assertEqual(self.run_pair('1.8', '1.9', 'maximum', 'response',
                                       'integer', 'number'), 1)
        # A new number request schema permits every previously offered integer.
        self.assertEqual(self.run_pair('1.9', '1.8', 'maximum', 'request',
                                       'integer', 'number'), 0)

    def test_exclusive_bounds_remain_unsupported(self):
        self.assertEqual(self.run_pair('2', '1', 'exclusiveMaximum', 'request', 'integer'), 2)
        self.assertEqual(self.run_pair('1', '2', 'exclusiveMinimum', 'request', 'integer'), 2)

    def test_decimal_exponent_carry_and_borrow(self):
        for old, new, expected in (
            ('1e-10000000000000000000', '9e-10000000000000000001', 1),
            ('4.1e-9999999999999999999', '41e-10000000000000000000', 0),
            ('0.000041e-9999999999999999999', '41e-10000000000000000005', 0),
            ('-0.000041e-9999999999999999999', '-4.10001e-10000000000000000004', 1),
        ):
            with self.subTest(old=old, new=new):
                self.assertEqual(self.run_pair(old, new), expected)

    def test_selective_lexing_preserves_other_value_shapes(self):
        source = r'{"noise":[-8.5e-7," 0.31 \"maximum\":8.8",{"default":1.20}],"ma\u0078imum":0.30000000000000001,"ordinary":0.30000000000000001,"enum":[true,1,1.1e0,1.10000000000000001],"default":1.00}'
        parsed = json.loads(source, object_pairs_hook=unique_json, parse_float=exact_float_parser(source))
        self.assertEqual(parsed['maximum'].token, '0.30000000000000001')
        self.assertIs(type(parsed['ordinary']), float)
        self.assertIs(type(parsed['noise'][0]), float)
        self.assertIs(type(parsed['default']), float)
        self.assertEqual([item.token for item in parsed['enum'][2:]],
                         ['1.1e0', '1.10000000000000001'])
        self.assertEqual(json.dumps(parsed, sort_keys=True), json.dumps(json.loads(source), sort_keys=True))
        validated = Document({'openapi': '3.0.3', 'paths': {}})
        schema = validated.schema({'type': 'number', 'enum': parsed['enum'], 'default': parsed['default']}, 'fixture', ())
        self.assertEqual(schema['enum'], {
            ('bool', True),
            ('number', 2, '1', '1'),
            ('number', 2, '1', '11'),
            ('number', 2, '1', '110000000000000001'),
        })
        self.assertEqual(schema['default'], '1.0')
