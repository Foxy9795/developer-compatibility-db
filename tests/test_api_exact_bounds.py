import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

TOOL = Path(__file__).resolve().parents[1] / 'tools' / 'api-breakcheck'
sys.path.insert(0, str(TOOL))
from api_breakcheck import Document, bound_float_parser, unique_json

CLI = TOOL / 'api_breakcheck.py'


class ExactBounds(unittest.TestCase):
    def run_pair(self, old, new, bound='maximum', side='request'):
        def doc(value):
            schema = {'type': 'number', bound: 'REPLACE_NUMBER'}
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
            baseline.write_bytes(doc(old))
            candidate.write_bytes(doc(new))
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
        source = r'{"noise":[-8.5e-7," 0.31 \"maximum\":8.8",{"default":1.20}],"ma\u0078imum":0.30000000000000001,"ordinary":0.30000000000000001,"enum":[true,1,1.1e0],"default":1.00}'
        parsed = json.loads(source, object_pairs_hook=unique_json, parse_float=bound_float_parser(source))
        self.assertEqual(parsed['maximum'].token, '0.30000000000000001')
        self.assertIs(type(parsed['ordinary']), float)
        self.assertIs(type(parsed['noise'][0]), float)
        self.assertEqual(json.dumps(parsed, sort_keys=True), json.dumps(json.loads(source), sort_keys=True))
        validated = Document({'openapi': '3.0.3', 'paths': {}})
        schema = validated.schema({'type': 'number', 'enum': parsed['enum'], 'default': parsed['default']}, 'fixture', ())
        self.assertIn(('bool', True), schema['enum'])
        self.assertIn(('number', 1), schema['enum'])
        self.assertIn(('number', 1.1), schema['enum'])
        self.assertEqual(schema['default'], '1.0')
