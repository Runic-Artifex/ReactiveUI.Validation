#!/usr/bin/env python3
# Copyright (c) 2026 Runic Artifex. Licensed under the MIT license.
"""Adversarial cases for strict native evidence, not native compiler simulations."""

from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


VERIFY = load("verify_native_validation", "verify-native-validation.py")
CORE_TESTS = load("package_test_fixtures", "test_verify_packages.py")


class NativeGateTests(unittest.TestCase):
    def test_baseline_requires_both_validation_diagnostics(self):
        lines = [f"Program.cs(42,9): error {code}: Using member 'ReactiveUI.Validation.Extensions.{method}' requires contract" for code in ("IL2026", "IL3050") for method in ("ValidationRule", "BindValidationState")]
        VERIFY.verify_expected_failure(1, "\n".join(lines))
        for code, text in ((0, "\n".join(lines)), (1, lines[0]),
                           (1, "error NU1301: Unable to load service index"),
                           (1, "\n".join(lines).replace("ReactiveUI.Validation", "Other.Library")),
                           (1, "\n".join(lines) + "\nProgram.cs(1,1): error CS1002: ; expected"),
                           (1, "\n".join(lines) + "\nOther.cs(1,1): error IL2026: Using member 'Other.Unsafe'"),
                           (1, "\n".join(lines) + "\nProgram.cs(1,1): error IL3050: Using member 'ReactiveUI.Validation.OtherUnsafe'")):
            with self.subTest(code=code, text=text), self.assertRaises(ValueError):
                VERIFY.verify_expected_failure(code, text)

    def test_native_targets_are_both_checked(self):
        graph = CORE_TESTS.consumer_graph()
        graph["targets"]["net10.0/linux-x64"] = deepcopy(graph["targets"]["net10.0"])
        VERIFY.verify_native_graph(graph, False, CORE_TESTS.PINS, CORE_TESTS.VERSION, "linux-x64")
        del graph["targets"]["net10.0/linux-x64"][f"RunicArtifex.DynamicData/{CORE_TESTS.PINS['runicartifex.dynamicdata']}"]
        with self.assertRaisesRegex(ValueError, "Missing"):
            VERIFY.verify_native_graph(graph, False, CORE_TESTS.PINS, CORE_TESTS.VERSION, "linux-x64")
        graph = CORE_TESTS.consumer_graph()
        with self.assertRaisesRegex(ValueError, "exact consumer targets"):
            VERIFY.verify_native_graph(graph, False, CORE_TESTS.PINS, CORE_TESTS.VERSION, "linux-x64")

    def test_legacy_baseline_cohort_is_not_reinterpreted_as_the_current_pin(self):
        current = CORE_TESTS.PINS
        legacy = VERIFY.legacy_pins(current)
        self.assertEqual(legacy["runic.dynamicdata"], VERIFY.DEPENDENCIES.LEGACY_VERSION)
        self.assertEqual(legacy["runic.dynamicdata.reactive"], VERIFY.DEPENDENCIES.LEGACY_VERSION)
        self.assertNotIn("runicartifex.dynamicdata", legacy)
        self.assertNotIn("runicartifex.dynamicdata.reactive", legacy)
        # The baseline was built on ReactiveUI 26.0.1; the current cohort pin does not apply to it.
        self.assertEqual(legacy["reactiveui"], VERIFY.DEPENDENCIES.LEGACY_REACTIVE_UI_VERSION)
        self.assertEqual(legacy["reactiveui.reactive"], VERIFY.DEPENDENCIES.LEGACY_REACTIVE_UI_VERSION)
        graph = CORE_TESTS.consumer_graph()
        current_identity = f"RunicArtifex.DynamicData/{current['runicartifex.dynamicdata']}"
        legacy_identity = f"Runic.DynamicData/{legacy['runic.dynamicdata']}"
        graph["libraries"][legacy_identity] = graph["libraries"].pop(current_identity)
        graph["targets"]["net10.0"][legacy_identity] = graph["targets"]["net10.0"].pop(current_identity)
        for package in ("ReactiveUI", "ReactiveUI.Core"):
            current_package = f"{package}/{current['reactiveui']}"
            legacy_package = f"{package}/{legacy['reactiveui']}"
            graph["libraries"][legacy_package] = graph["libraries"].pop(current_package)
            graph["targets"]["net10.0"][legacy_package] = graph["targets"]["net10.0"].pop(current_package)
        # The released baseline is the legacy Runic.ReactiveUI.Validation ID.
        current_validation = f"RunicArtifex.ReactiveUI.Validation/{CORE_TESTS.VERSION}"
        legacy_validation = f"Runic.ReactiveUI.Validation/{CORE_TESTS.VERSION}"
        with self.assertRaisesRegex(ValueError, "Forbidden dependencies.*runicartifex.reactiveui.validation"):
            VERIFY.verify_native_graph(graph, False, legacy, CORE_TESTS.VERSION)
        graph["libraries"][legacy_validation] = graph["libraries"].pop(current_validation)
        graph["targets"]["net10.0"][legacy_validation] = graph["targets"]["net10.0"].pop(current_validation)
        VERIFY.verify_native_graph(graph, False, legacy, CORE_TESTS.VERSION)
        with self.assertRaisesRegex(ValueError, "Forbidden dependencies"):
            VERIFY.verify_native_graph(graph, False, current, CORE_TESTS.VERSION)
        graph["libraries"][current_identity] = {"type": "package"}
        graph["targets"]["net10.0"][current_identity] = {}
        with self.assertRaisesRegex(ValueError, "Forbidden dependencies"):
            VERIFY.verify_native_graph(graph, False, legacy, CORE_TESTS.VERSION)

    def test_only_the_released_baseline_uses_the_legacy_local_feed(self):
        with tempfile.TemporaryDirectory() as temp:
            for legacy in (False, True):
                config = ET.parse(VERIFY.write_config(Path(temp), Path(temp) / "validation", legacy)).getroot()
                sources = {node.get("key"): node.get("value") for node in config.iter("add")}
                patterns = {node.get("key"): [item.get("pattern") for item in node] for node in config.iter("packageSource")}
                with self.subTest(legacy=legacy):
                    self.assertEqual(sources.get("dynamicdata"), str(VERIFY.DEPENDENCIES.FEED) if legacy else None)
                    self.assertEqual(patterns["nuget.org"], ["*"])
                    self.assertEqual(patterns.get("dynamicdata"), ["Runic.DynamicData*"] if legacy else None)
                    self.assertEqual(patterns["validation"], ["Runic.ReactiveUI.Validation*" if legacy else "RunicArtifex.ReactiveUI.Validation*"])

    def test_any_project_reference_is_rejected(self):
        graph = CORE_TESTS.consumer_graph()
        graph["libraries"]["ApplicationAdapter/1.0"] = {"type": "project"}
        with self.assertRaisesRegex(ValueError, "project references"):
            VERIFY.verify_native_graph(graph, False, CORE_TESTS.PINS, CORE_TESTS.VERSION)

    def test_suppression_and_preservation_escape_hatches_are_rejected(self):
        for name, source in (("App.csproj", '<Project><PropertyGroup><NoWarn>IL2026</NoWarn></PropertyGroup></Project>'),
                             ("App.csproj", '<Project><ItemGroup><ProjectReference Include="../../src/Library.csproj" /></ItemGroup></Project>'),
                             ("App.csproj", '<Project><ItemGroup><TrimmerRootAssembly Include="Library" /></ItemGroup></Project>'),
                             ("App.cs", '#pragma warning disable IL2026'),
                             ("App.cs", '#pragma warning disable 2026'),
                             ("App.csproj", '<Project><PropertyGroup><RunAnalyzers>false</RunAnalyzers></PropertyGroup></Project>'),
                             ("App.csproj", '<Project><PropertyGroup><SuppressTrimAnalysisWarnings>true</SuppressTrimAnalysisWarnings></PropertyGroup></Project>'),
                             ("App.csproj", '<Project><PropertyGroup><SuppressAotAnalysisWarnings>true</SuppressAotAnalysisWarnings></PropertyGroup></Project>'),
                             ("App.csproj", '<Project><PropertyGroup><EnableAotAnalyzer>false</EnableAotAnalyzer></PropertyGroup></Project>'),
                             ("App.cs", '[DynamicDependency("Setter")]'),
                             (".editorconfig", 'dotnet_diagnostic.IL2026.severity = warning')):
            with self.subTest(source=source), tempfile.TemporaryDirectory() as temp:
                folder = Path(temp)
                (folder / name).write_text(source)
                with self.assertRaises(ValueError):
                    VERIFY.guard_consumer_sources(folder)

    def test_all_required_cases_must_pass_exactly_once(self):
        records = [json.dumps({"case": case, "passed": True}) for case in VERIFY.CASES]
        VERIFY.verify_runtime("\n".join(records))
        for lines in (records[:-1], records + records[:1], [line.replace('true', 'false') for line in records]):
            with self.subTest(lines=lines), self.assertRaises(ValueError):
                VERIFY.verify_runtime("\n".join(lines))

    def test_incomplete_report_replaces_prior_success_and_keeps_partial_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp)
            (output / "results.json").write_text(json.dumps({"completed": True, "checks": [{"name": "old"}]}))
            report = {"source": "current", "checks": []}
            VERIFY.initialize_report(output, report)
            report["checks"].append({"name": "current-first", "passed": True})
            VERIFY.write_report(output, report)
            actual = json.loads((output / "results.json").read_text())
            self.assertFalse(actual["completed"])
            self.assertEqual(actual["checks"], [{"name": "current-first", "passed": True}])


if __name__ == "__main__":
    unittest.main()
