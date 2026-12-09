import base64
import csv
import hashlib
import io
import json
import unittest
import zipfile

import test_cli
from test_cli import cmd
from wheel_relay.extras import BACKEND, BACKEND_VERSION, PROFILE, backend_supported
from wheel_relay.model import digest, lock


@unittest.skipUnless(backend_supported(), "experimental extras profile requires exact standalone backend")
class ExtrasIntentTests(unittest.TestCase):
    setUp = test_cli.WheelRelayTests.setUp
    write_lock = test_cli.WheelRelayTests.write_lock
    do_bundle = test_cli.WheelRelayTests.do_bundle

    def wheel(self, name, *, deps=(), extras=(), version="1.0", metadata="2.3", requires_python=None, malformed_header=None, body="", encoded_name=False):
        project = name.replace("-", "_")
        info = f"{project}-{version}.dist-info"
        header_name = name
        if encoded_name:
            header_name = "=?utf-8?b?" + base64.b64encode(name.encode()).decode() + "?="
        fields = [f"Metadata-Version: {metadata}", f"Name: {header_name}", f"Version: {version}"]
        if malformed_header is not None:
            fields.append(malformed_header)
        if requires_python:
            fields.append(f"Requires-Python: {requires_python}")
        fields.extend(f"Provides-Extra: {e}" for e in extras)
        fields.extend(f"Requires-Dist: {r}" for r in deps)
        files = {
            f"{project}/__init__.py": b"raise AssertionError('fixture package executed')\n",
            f"{info}/METADATA": ("\n".join(fields) + "\n\n" + body).encode("utf-8", "surrogateescape"),
            f"{info}/WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        }
        rows = io.StringIO(newline="")
        writer = csv.writer(rows, lineterminator="\n")
        for path, data in sorted(files.items()):
            hash_ = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
            writer.writerow((path, "sha256=" + hash_, len(data)))
        writer.writerow((f"{info}/RECORD", "", ""))
        files[f"{info}/RECORD"] = rows.getvalue().encode()
        path = self.wheelhouse / f"{project}-{version}-py3-none-any.whl"
        with zipfile.ZipFile(path, "x") as archive:
            for key, data in sorted(files.items()):
                archive.writestr(zipfile.ZipInfo(key), data)
        return {"name": name, "version": version, "sha256": [hashlib.sha256(path.read_bytes()).hexdigest()]}

    def bind(self, roots, *, windows=False, python_profile=None):
        self.marker_path = self.base / "saved-markers.json"
        self.intent_path = self.base / "trusted-extra-intent.json"
        cmd("marker-env", "--output", self.marker_path)
        saved = json.loads(self.marker_path.read_text())
        if windows:
            self.target.write_text(json.dumps(dict(json.loads(self.target.read_text()),
                                                   platform="win-amd64", tags=["py3-none-any"])))
            saved["target_sha256"] = digest(json.loads(self.target.read_text()))
            saved["environment"].update(sys_platform="win32", platform_system="Windows", os_name="nt")
            self.marker_path.write_text(json.dumps(saved))
        if python_profile:
            minor, full = python_profile
            target = dict(json.loads(self.target.read_text()), python=minor, tags=["py3-none-any"])
            self.target.write_text(json.dumps(target))
            saved["target_sha256"] = digest(target)
            saved["environment"].update(python_version=minor, python_full_version=full)
            self.marker_path.write_text(json.dumps(saved))
        self.intent = {
            "schema": 1, "profile": PROFILE,
            "target_sha256": digest(json.loads(self.target.read_text())),
            "trusted_lock_sha256": digest(lock(json.loads(self.lock.read_text()))),
            "marker_env_sha256": digest(saved), "roots": roots,
        }
        self.intent_path.write_text(json.dumps(self.intent))
        self.do_bundle()

    def audit(self, *, opt_in=True, expect=0):
        fields = ("--extra-intent", self.intent_path) if opt_in else ()
        return cmd("check-deps", "--bundle", self.bundle, "--trusted-lock", self.lock,
                   "--marker-env", self.marker_path, *fields, expect=expect)

    def test_chain_self_cycle_late_activation_and_scalar_source(self):
        self.write_lock(
            self.wheel("app", extras=("feature", "second"), deps=(
                'base-dep; extra != "feature"',
                'app[second]; extra == "feature"',
                'bridge[child]; extra == "second"',
                'not-present; extra == "feature" and extra == "second"',
                'never-linux; extra == "feature" and sys_platform == "linux"',
            )),
            self.wheel("bridge", extras=("child", "late"), deps=(
                'app[feature]; extra == "child"',
                'bridge[late]; extra == "child"',
                'leaf; extra == "late"',
            )),
            self.wheel("peer", extras=("feature",), deps=('wrong-package; extra == "feature"',)),
            self.wheel("base-dep"), self.wheel("leaf"),
        )
        self.bind({"app": ["FEATURE"]}, windows=True)
        report = json.loads(self.audit().stdout)
        self.assertEqual(report, {
            "active_dependency_edges": 6, "runtime_proven": False,
            "scope": PROFILE, "status": "pass", "wheels": 5,
        })
        self.assertEqual(json.loads(self.audit(opt_in=False).stdout)["active_dependency_edges"], 1)

    def test_missing_transitive_leaf(self):
        self.write_lock(
            self.wheel("app", deps=("bridge[child]",)),
            self.wheel("bridge", extras=("child",), deps=('leaf; extra == "child"',)),
        )
        self.bind({"app": []})
        self.assertIn("bridge: missing required leaf", self.audit(expect=1).stderr)
        self.assertIn("requests extras", self.audit(opt_in=False, expect=1).stderr)

    def test_wrong_transitive_pin_fails(self):
        self.write_lock(
            self.wheel("app", deps=("bridge[child]",)),
            self.wheel("bridge", extras=("child",), deps=('leaf>=2; extra == "child"',)),
            self.wheel("leaf"),
        )
        self.bind({"app": []})
        self.assertIn("is not satisfied by leaf==1.0", self.audit(expect=1).stderr)

    def test_multiple_parents_union_counts_each_row_once(self):
        self.write_lock(
            self.wheel("first", deps=("bridge[one]",)), self.wheel("second", deps=("bridge[two]",)),
            self.wheel("bridge", extras=("one", "two"),
                       deps=('leaf; extra == "one" or extra == "two"', 'leaf-two; extra == "two"')),
            self.wheel("leaf"), self.wheel("leaf-two"),
        )
        self.bind({"first": [], "second": []})
        self.assertEqual(json.loads(self.audit().stdout)["active_dependency_edges"], 4)

    def test_unknown_destination_extra_not_reported_as_missing_wheel(self):
        self.write_lock(self.wheel("app", deps=("bridge[undeclared]",)), self.wheel("bridge"))
        self.bind({"app": []})
        self.assertIn("requested extra undeclared is not declared", self.audit(expect=1).stderr)

    def test_unknown_root_extra(self):
        self.write_lock(self.wheel("app", extras=("known",)))
        self.bind({"app": ["unknown"]})
        self.assertIn("requested extra unknown is not declared", self.audit(expect=1).stderr)

    def test_modern_noncanonical_extra_rejected(self):
        self.write_lock(self.wheel("app", extras=("foo_bar",)))
        self.bind({"app": []})
        self.assertIn("noncanonical modern Provides-Extra", self.audit(expect=1).stderr)

    def test_legacy_extra_normalizes(self):
        self.write_lock(self.wheel("app", extras=("Foo_Bar",), metadata="2.2", deps=(
            'leaf; extra == "foo-bar"',)), self.wheel("leaf"))
        self.bind({"app": ["FOO.Bar"]})
        self.assertEqual(json.loads(self.audit().stdout)["active_dependency_edges"], 1)

    def test_legacy_collision_rejected(self):
        self.write_lock(self.wheel("app", extras=("foo_bar", "foo.bar"), metadata="2.2"))
        self.bind({"app": []})
        self.assertIn("ambiguous duplicate Provides-Extra", self.audit(expect=1).stderr)

    def test_future_metadata_rejected(self):
        self.write_lock(self.wheel("app", metadata="2.6"))
        self.bind({"app": []})
        self.assertIn("unsupported Metadata-Version", self.audit(expect=1).stderr)

    def test_unsupported_marker_refused_even_when_branch_inactive(self):
        self.write_lock(self.wheel("app", deps=(
            'never; sys_platform == "not-an-os" and "foo" in dependency_groups',
        )))
        # Older supported packaging versions can reject this in bundle assembly
        # rather than during audit, which also fails closed.
        from wheel_relay.model import Requirement
        try:
            Requirement('never; "foo" in dependency_groups')
        except ValueError:
            self.skipTest("older packaging cannot parse unsupported marker")
        self.bind({"app": []})
        self.assertIn("unsupported dependency marker variable", self.audit(expect=1).stderr)

    def test_independent_digests_and_incomplete_markers(self):
        self.write_lock(self.wheel("app"))
        self.bind({"app": []})
        for field in ("trusted_lock_sha256", "target_sha256", "marker_env_sha256"):
            with self.subTest(field=field):
                self.intent_path.write_text(json.dumps(dict(self.intent, **{field: "0"*64})))
                self.assertIn(field + " disagrees", self.audit(expect=1).stderr)
        saved = json.loads(self.marker_path.read_text())
        del saved["environment"]["sys_platform"]
        self.marker_path.write_text(json.dumps(saved))
        self.assertIn("Marker values requires exactly", self.audit(expect=1).stderr)

    def test_duplicate_raw_or_normalized_root_and_duplicate_normalized_extra(self):
        self.write_lock(self.wheel("root-pkg", extras=("a-b",)))
        self.bind({"root-pkg": []})
        self.intent_path.write_text(json.dumps(self.intent).replace(
            '"root-pkg": []', '"root-pkg": [], "root-pkg": []'))
        self.assertIn("Duplicate JSON member", self.audit(expect=1).stderr)
        for roots, expected in [
            ({"root-pkg": [], "Root_Pkg": []}, "duplicate normalized root"),
            ({"root-pkg": ["a-b", "a_b"]}, "duplicate normalized extras"),
            ({"root-pkg": [False]}, "Extra names must be"),
            ({"no-pin": []}, "is not pinned"),
        ]:
            self.intent_path.write_text(json.dumps(dict(self.intent, roots=roots)))
            self.assertIn(expected, self.audit(expect=1).stderr)

    def test_do_not_accept_evidence_from_incoming_bundle(self):
        self.write_lock(self.wheel("app"))
        self.bind({"app": []})
        original = self.intent_path
        self.intent_path = self.bundle / "extra-intent.json"
        self.intent_path.write_bytes(original.read_bytes())
        self.assertIn("outside the incoming bundle", self.audit(expect=1).stderr)

    def test_raw_variable_variable_extra_is_never_certified(self):
        self.write_lock(self.wheel("app", extras=("sys-platform",), deps=(
            "absent; extra == sys_platform",
        )))
        self.bind({"app": ["sys-platform"]})
        result = self.audit(expect=1)
        self.assertIn("exactly one variable with one literal", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_raw_variable_variable_platform_is_never_certified(self):
        self.write_lock(self.wheel("app", deps=("audit-absent; sys_platform == sys_platform",)))
        self.bind({"app": []})
        result = self.audit(expect=1)
        self.assertIn("exactly one variable with one literal", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_inactive_comparison_and_terminal_malformed_marker_are_rejected(self):
        self.write_lock(self.wheel("one", deps=(
            'absent; sys_platform == "not-an-os" and (python_version == sys_platform or extra == "x")',
        )))
        self.bind({"one": []})
        self.assertIn("exactly one variable with one literal", self.audit(expect=1).stderr)
        self.write_lock(self.wheel("two", deps=('absent; extra == "x" and',)))
        result = self.do_bundle(expect=1, output=self.base / "bad")
        self.assertEqual(result.stdout, "")
        self.assertIn("Expected", result.stderr)

    def test_leaf_marker_node_limit_refuses_without_receipt(self):
        marker = " or ".join(['sys_platform == "not-an-os"'] * 129)
        self.write_lock(self.wheel("app", deps=("absent; " + marker,)))
        self.bind({"app": []})
        result = self.audit(expect=1)
        self.assertEqual(result.stdout, "")
        self.assertIn("marker exceeds the node limit", result.stderr)

    def test_json_nesting_is_normal_user_correctable_failure(self):
        self.write_lock(self.wheel("app"))
        self.bind({"app": []})
        self.intent_path.write_text(("[" * 2000) + ("]" * 2000))
        result = self.audit(expect=1)
        self.assertEqual(result.stdout, "")
        self.assertNotIn("Traceback", result.stderr)
        self.assertRegex(result.stderr, r"FAILED: .*?(nesting is too deep|must be an object)")

    def test_aggregate_callbacks_reject_before_retaining_and_skip_body(self):
        import email
        from unittest.mock import patch
        from wheel_relay.extras import BoundedMetadata
        from wheel_relay.model import RelayError
        x = BoundedMetadata()
        msg = email.message_from_string("Requires-Dist: leaf\nDescription: hello\n\n" + "body" * 1000)
        with patch("wheel_relay.extras.MAX_REQUIRES_DIST", 1):
            x.collect("first", msg)
            self.assertEqual(set(x["first"]), {"requires-dist"})
            self.assertLess(x.header_bytes, 100)
            with self.assertRaisesRegex(RelayError, "aggregate metadata"):
                x.collect("second", msg)
            self.assertNotIn("second", x)
        x = BoundedMetadata()
        with patch("wheel_relay.extras.MAX_RETAINED_HEADER_BYTES", 10):
            with self.assertRaisesRegex(RelayError, "aggregate metadata"):
                x.collect("first", msg)
            self.assertEqual(x, {})

    def test_already_active_rows_still_charge_iteration_budget(self):
        from unittest.mock import patch
        from wheel_relay.extras import audit_extras
        from wheel_relay.model import RelayError, Version, default_environment
        metadata = {
            "one": {"metadata-version": ["2.3"], "provides-extra": ["fast"],
                    "requires-dist": ["two"]},
            "two": {"metadata-version": ["2.3"]},
        }
        with patch("wheel_relay.extras.MAX_MARKER_WORK", 2):
            with self.assertRaisesRegex(RelayError, "scan or evaluation limit"):
                audit_extras(metadata, {"one": Version("1.0"), "two": Version("1.0")},
                             default_environment(), {"one": ["fast"]}, Version("3.12"), [])


    def test_numeric_extra_names_use_exact_canonical_strings(self):
        self.write_lock(self.wheel("app", extras=("1", "01"), deps=(
            'missing; extra == "1" and extra != "01"',
        )))
        self.bind({"app": ["1"]})
        self.assertIn("missing required missing", self.audit(expect=1).stderr)
        self.intent_path.write_text(json.dumps(dict(self.intent, roots={"app": ["01"]})))
        self.assertEqual(json.loads(self.audit().stdout)["active_dependency_edges"], 0)

    def test_non_version_string_ordering_is_unsupported(self):
        self.write_lock(self.wheel("app", deps=('missing; os_name < "z"',)))
        self.bind({"app": []})
        self.assertIn("unsupported string comparison for os_name", self.audit(expect=1).stderr)

    def test_non_version_numeric_looking_string_is_not_a_version(self):
        self.write_lock(self.wheel("app", deps=('missing; platform_machine == "01"',)))
        self.bind({"app": []})
        saved = json.loads(self.marker_path.read_text())
        saved["environment"]["platform_machine"] = "1"
        self.marker_path.write_text(json.dumps(saved))
        self.intent_path.write_text(json.dumps(dict(self.intent, marker_env_sha256=digest(saved))))
        self.assertEqual(json.loads(self.audit().stdout)["active_dependency_edges"], 0)

    def test_version_specifier_and_string_containment_are_typed(self):
        target_version = json.loads(self.target.read_text())["python"]
        self.write_lock(self.wheel("app", deps=(
            f'leaf; python_version == "{target_version}.*" and "win" in sys_platform',
            'missing; python_version < "1"',
        )), self.wheel("leaf"))
        self.bind({"app": []}, windows=True)
        self.assertEqual(json.loads(self.audit().stdout)["active_dependency_edges"], 1)


    def test_backend_specific_prerelease_edges_and_requires_python(self):
        self.write_lock(self.wheel("app", requires_python="<3.14.0.post1", deps=(
            'leaf<3.14.0.post1; python_full_version < "3.14.0.post1"',
        )), self.wheel("leaf", version="3.14.0rc1"))
        self.bind({"app": []}, python_profile=("3.14", "3.14.0rc1"))
        report = json.loads(self.audit().stdout)
        self.assertEqual(report["active_dependency_edges"], 1)
        self.assertEqual(report["scope"], PROFILE)

    def test_old_profile_label_does_not_unlock_an_audit(self):
        self.write_lock(self.wheel("app"))
        self.bind({"app": []})
        self.intent_path.write_text(json.dumps(dict(self.intent, profile="metadata-scalar-v1")))
        self.assertIn("Unsupported extra intent profile", self.audit(expect=1).stderr)


    def test_mixed_version_string_platform_fields_refuse_before_evaluation(self):
        self.write_lock(self.wheel("app", deps=(
            'missing; platform_release == "24"',
        )))
        self.bind({"app": []})
        saved = json.loads(self.marker_path.read_text())
        saved["environment"]["platform_release"] = "24.0"
        self.marker_path.write_text(json.dumps(saved))
        self.intent_path.write_text(json.dumps(dict(self.intent, marker_env_sha256=digest(saved))))
        result = self.audit(expect=1)
        self.assertEqual(result.stdout, "")
        self.assertIn("unsupported dependency marker variable platform_release", result.stderr)

    def test_platform_version_is_rejected_even_in_an_inactive_arm(self):
        self.write_lock(self.wheel("app", deps=(
            'missing; sys_platform == "not-an-os" and platform_version == "24"',
        )))
        self.bind({"app": []})
        self.assertIn("unsupported dependency marker variable platform_version", self.audit(expect=1).stderr)


    def test_malformed_header_cannot_hide_dependency_from_opt_in(self):
        self.write_lock(self.wheel("app", malformed_header="Invalid core metadata header",
                                   deps=("absent",)))
        self.bind({"app": []})
        self.assertEqual(json.loads(self.audit(opt_in=False).stdout)["active_dependency_edges"], 0)
        result = self.audit(expect=1)
        self.assertEqual(result.stdout, "")
        self.assertIn("malformed core metadata header layout", result.stderr)

    def test_well_formed_nonempty_metadata_description_allowed(self):
        self.write_lock(self.wheel("app", body="An ordinary description.\n\nRequires-Dist: prose only"))
        self.bind({"app": []})
        self.assertEqual(json.loads(self.audit().stdout)["active_dependency_edges"], 0)


    def test_folded_valid_header_and_utf8_marker_are_read(self):
        self.write_lock(self.wheel("app", deps=('leaf;\n platform_machine == "México"',)),
                        self.wheel("leaf"))
        self.bind({"app": []})
        saved = json.loads(self.marker_path.read_text())
        saved["environment"]["platform_machine"] = "México"
        self.marker_path.write_text(json.dumps(saved))
        self.intent_path.write_text(json.dumps(dict(self.intent, marker_env_sha256=digest(saved))))
        self.assertEqual(json.loads(self.audit().stdout)["active_dependency_edges"], 1)

    def test_invalid_utf8_core_header_is_refused(self):
        self.write_lock(self.wheel("app", deps=('absent; platform_machine == "M\udcffxico"',)))
        self.bind({"app": []})
        result = self.audit(expect=1)
        self.assertEqual(result.stdout, "")
        self.assertIn("not valid UTF-8", result.stderr)

    def test_marker_literal_cannot_contain_a_set_of_specifiers(self):
        self.write_lock(self.wheel("one", deps=('absent; python_version != "3.12,>=3.13"',)))
        self.bind({"one": []}, python_profile=("3.11", "3.11.9"))
        first = self.audit(expect=1)
        self.assertEqual(first.stdout, "")
        self.assertIn("invalid version marker", first.stderr)

    def test_malformed_comma_version_operand_rejected_even_inactive(self):
        self.write_lock(self.wheel("app", deps=(
            'absent; sys_platform == "not-an-os" and python_version == "3.12,>=3.13"',
        )))
        self.bind({"app": []}, python_profile=("3.11", "3.11.9"))
        result = self.audit(expect=1)
        self.assertEqual(result.stdout, "")
        self.assertIn("invalid version marker", result.stderr)


    def test_encoded_word_dependency_cannot_change_machine_metadata(self):
        raw = "leaf"
        encoded = "=?utf-8?b?" + base64.b64encode(raw.encode()).decode() + "?="
        self.write_lock(self.wheel("app", deps=(encoded,)), self.wheel("leaf"))
        self.bind({"app": []})
        self.assertEqual(json.loads(self.audit(opt_in=False).stdout)["active_dependency_edges"], 1)
        result = self.audit(expect=1)
        self.assertEqual(result.stdout, "")
        self.assertIn("encoded-word syntax is unsupported in core metadata field requires-dist", result.stderr)

    def test_encoded_name_decoding_cannot_substitute_verified_identity(self):
        self.write_lock(self.wheel("app", encoded_name=True))
        self.bind({"app": []})
        result = self.audit(expect=1)
        self.assertEqual(result.stdout, "")
        self.assertIn("encoded-word syntax is unsupported in core metadata field name", result.stderr)

    def test_encoded_words_rejected_only_in_structured_headers(self):
        import email
        from wheel_relay.extras import BoundedMetadata
        from wheel_relay.model import RelayError
        for field in ("Name", "Version", "Metadata-Version", "Requires-Python", "Requires-Dist", "Provides-Extra"):
            with self.subTest(field=field):
                msg = email.message_from_string(f"{field}: =?utf-8?b?YQ==?=\n\n")
                with self.assertRaisesRegex(RelayError, "encoded-word syntax"):
                    BoundedMetadata().collect("app", msg)
        self.write_lock(self.wheel("app", malformed_header="Description: =?utf-8?b?YQ==?=",
                                   body="=?utf-8?b?YQ==?= is ordinary description text"))
        self.bind({"app": []})
        self.assertEqual(json.loads(self.audit().stdout)["active_dependency_edges"], 0)


class ExtraBackendTests(unittest.TestCase):
    setUp = ExtrasIntentTests.setUp
    wheel = ExtrasIntentTests.wheel
    bind = ExtrasIntentTests.bind
    audit = ExtrasIntentTests.audit
    write_lock = ExtrasIntentTests.write_lock
    do_bundle = ExtrasIntentTests.do_bundle

    def test_only_opt_in_requires_exact_standalone_backend(self):
        self.write_lock(self.wheel("app"))
        self.bind({"app": []})
        self.assertEqual(json.loads(self.audit(opt_in=False).stdout)["scope"], "base-metadata-only")
        if backend_supported():
            self.assertEqual(json.loads(self.audit().stdout)["scope"], PROFILE)
        else:
            result = self.audit(expect=1)
            self.assertEqual(result.stdout, "")
            self.assertIn(f"requires standalone {BACKEND}=={BACKEND_VERSION}", result.stderr)
