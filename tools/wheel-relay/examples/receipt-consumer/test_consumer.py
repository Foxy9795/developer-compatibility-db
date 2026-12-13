import json
from pathlib import Path
import unittest
from receipt_consumer import consume


rows = Path(__file__).resolve().parent / "evidence"
capture = json.loads((rows / "sim1-verify-0.3.2.json").read_text())
receipt = json.loads(capture["stdout"])
manifest, target = (receipt[k] for k in ("manifest_sha256", "target_sha256"))


def read(body=None, rc=0, m=manifest, t=target):
    return consume(rc, capture["stdout"] if body is None else body, m, t)


class ConsumerTests(unittest.TestCase):
    def test_exact_native_fixture(self):
        self.assertIs(json.loads(read())["runtime_proven"], False)

    def test_schema_negotiation(self):
        for value in (2, True, "1", None, 1.0):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "unsupported"):
                read(json.dumps(dict(receipt, schema=value)))

    def test_reject_old_plaintext(self):
        old = json.loads((rows / "sim1-verify-0.3.1.json").read_text())
        with self.assertRaises(ValueError):
            read(old["stdout"], old["exit"])

    def test_nonzero_with_stale_valid_stdout(self):
        missing = json.loads((rows / "sim1-missing-0.3.2.json").read_text())
        for stdout in (missing["stdout"], capture["stdout"]):
            with self.assertRaisesRegex(ValueError, "exited 1"):
                read(stdout, missing["exit"])

    def test_ambiguous_or_nonstandard_receipt(self):
        with self.assertRaisesRegex(ValueError, "duplicate receipt key: schema"):
            read(capture["stdout"].replace('"schema": 1', '"schema": 99, "schema": 1'))
        with self.assertRaisesRegex(ValueError, "nonstandard receipt constant"):
            read(capture["stdout"].replace('"schema": 1', '"schema": 1, "other": NaN'))

    def test_runtime_is_required_literal_false(self):
        for value in (True, "false", 0, None):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "runtime unproven"):
                read(json.dumps(dict(receipt, runtime_proven=value)))

    def test_no_wrong_generation_or_target(self):
        for args in ({"m": "0"*64}, {"t": "1"*64}):
            with self.assertRaisesRegex(ValueError, "approved handoff"):
                read(**args)

    def test_no_unmatched_trust_or_wrong_scope(self):
        for changed in ({"matched_trusted_lock": False}, {"matched_trusted_target": False},
                        {"scope": "prove"}, {"status": "fail"}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                read(json.dumps(receipt | changed))

    def test_deterministic_whitespace_key_order_and_additive_fields(self):
        equivalent = dict(reversed(list(receipt.items())))
        self.assertEqual(read(), read(json.dumps(equivalent, indent=8)))
        self.assertEqual(read(), read(json.dumps(equivalent | {"annotation": "ignored"})))
