#!/usr/bin/env python3
# Copyright (c) 2026 Runic Artifex. Licensed under the MIT license.
"""Negative dependency-cohort cases for the independent package consumer gate."""

from copy import deepcopy
import base64
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

SPEC = importlib.util.spec_from_file_location("verify_packages", Path(__file__).with_name("verify-packages.py"))
VERIFY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VERIFY)
PINS = VERIFY.dependency_pins(Path(__file__).resolve().parent.parent)
VERSION = "8.1.0-runic.0.790"


def consumer_graph(reactive=False, framework="net10.0"):
    """A minimal resolved cohort for one consumer target, including the shared ReactiveUI core and Primitives floor."""
    suffix = ".Reactive" if reactive else ""
    identities = [
        f"RunicArtifex.ReactiveUI.Validation{suffix}/{VERSION}",
        f"RunicArtifex.DynamicData{suffix}/{PINS[f'runicartifex.dynamicdata{suffix}'.casefold()]}",
        f"ReactiveUI{suffix}/{PINS[f'reactiveui{suffix}'.casefold()]}",
        f"ReactiveUI.Core/{PINS[f'reactiveui{suffix}'.casefold()]}",
        f"ReactiveUI.Primitives/{PINS['reactiveui.primitives']}",
    ]
    if reactive:
        identities += [f"ReactiveUI.Primitives.Reactive/{PINS['reactiveui.primitives.reactive']}", "System.Reactive/7.0.0"]
    return {"libraries": {name: {"type": "package"} for name in identities},
            "targets": {framework: {name: {} for name in identities}}}


def package_metadata(reactive=False):
    """A valid shipped nuspec with one group per target; unrelated allowed dependencies remain permitted."""
    suffix = ".Reactive" if reactive else ""
    primitives = "".join(f'<dependency id="{name}" version="{PINS[name.casefold()]}" />' for name in VERIFY.primitives_ids(reactive))
    groups = "".join(f'''<group targetFramework="{framework}">
          <dependency id="RunicArtifex.DynamicData{suffix}" version="{PINS[f'runicartifex.dynamicdata{suffix}'.casefold()]}" />
          <dependency id="ReactiveUI{suffix}" version="{PINS[f'reactiveui{suffix}'.casefold()]}" />
          {primitives}
          <dependency id="Splat" version="22.1.1" />
        </group>''' for framework in VERIFY.LIBRARY_FRAMEWORKS)
    return ET.fromstring(f'''<package xmlns="http://schemas.microsoft.com/packaging/2013/05/nuspec.xsd">
      <metadata><id>RunicArtifex.ReactiveUI.Validation{suffix}</id><version>{VERSION}</version>
        <copyright>Copyright (c) ReactiveUI and Contributors</copyright>
        <dependencies>{groups}</dependencies>
      </metadata></package>''')


class PackageCohortTests(unittest.TestCase):
    def test_both_valid_flavors_and_shared_core_are_allowed(self):
        for reactive in (False, True):
            for framework in VERIFY.LIBRARY_FRAMEWORKS:
                VERIFY.verify_graph(consumer_graph(reactive, framework), reactive, PINS, VERSION, framework)
            self.assertEqual(VERIFY.verify_metadata(package_metadata(reactive), reactive, PINS), VERSION)

    def test_consumer_sdk_builds_every_target_it_supports(self):
        self.assertEqual(VERIFY.consumer_frameworks("11.0.100"), ("net10.0", "net11.0"))
        self.assertEqual(VERIFY.consumer_frameworks("10.0.115"), ("net10.0",))
        with self.assertRaises(ValueError):
            VERIFY.consumer_frameworks("9.0.300")

    def test_each_target_group_must_pin_the_cohort_and_primitives_floor(self):
        for reactive in (False, True):
            suffix = ".Reactive" if reactive else ""
            for identity in (f"RunicArtifex.DynamicData{suffix}", f"ReactiveUI{suffix}", *VERIFY.primitives_ids(reactive)):
                for framework in VERIFY.LIBRARY_FRAMEWORKS:
                    with self.subTest(reactive=reactive, name=identity, framework=framework):
                        metadata = package_metadata(reactive)
                        group = next(item for item in metadata.findall("n:metadata/n:dependencies/n:group", VERIFY.NS)
                                     if item.get("targetFramework") == framework)
                        dependency = next(item for item in group.findall("n:dependency", VERIFY.NS) if item.get("id") == identity)
                        dependency.set("version", "10.4.0")
                        with self.assertRaisesRegex(ValueError, "central pin"):
                            VERIFY.verify_metadata(metadata, reactive, PINS)

    def test_package_must_declare_one_group_per_target(self):
        for framework in VERIFY.LIBRARY_FRAMEWORKS:
            with self.subTest(missing=framework):
                metadata = package_metadata()
                dependencies = metadata.find("n:metadata/n:dependencies", VERIFY.NS)
                dependencies.remove(next(item for item in dependencies if item.get("targetFramework") == framework))
                with self.assertRaisesRegex(ValueError, "one dependency group per target"):
                    VERIFY.verify_metadata(metadata, False, PINS)
        metadata = package_metadata()
        ET.SubElement(metadata.find("n:metadata/n:dependencies", VERIFY.NS), f"{{{VERIFY.NS['n']}}}group",
                      {"targetFramework": "net9.0"})
        with self.assertRaisesRegex(ValueError, "one dependency group per target"):
            VERIFY.verify_metadata(metadata, False, PINS)

    def test_floor_below_the_primitives_pin_is_a_generation_mismatch(self):
        for reactive in (False, True):
            for name in VERIFY.primitives_ids(reactive):
                with self.subTest(reactive=reactive, name=name):
                    graph = consumer_graph(reactive)
                    identity = f"{name}/{PINS[name.casefold()]}"
                    graph["libraries"][f"{name}/10.4.0"] = graph["libraries"].pop(identity)
                    with self.assertRaisesRegex(ValueError, "must resolve package"):
                        VERIFY.verify_graph(graph, reactive, PINS, VERSION)

    def test_transitive_upstream_and_opposite_flavors_are_rejected(self):
        cases = {
            False: ["dynamicdata/9.4.1", "DynamicData.Reactive/9.4.1",
                    f"RunicArtifex.DynamicData.Reactive/{PINS['runicartifex.dynamicdata.reactive']}",
                    "Runic.DynamicData/10.0.0-runic.5", "RUNIC.DYNAMICDATA.REACTIVE/10.0.0-runic.30",
                    f"RunicArtifex.ReactiveUI.Validation.Reactive/{VERSION}",
                    f"Runic.ReactiveUI.Validation/{VERSION}", "runic.reactiveui.validation.reactive/8.1.0-runic.0.790.17",
                    f"ReactiveUI.Reactive/{PINS['reactiveui.reactive']}", "System.Reactive/7.0.0"],
            True: ["DynamicData/9.4.1", "DYNAMICDATA.REACTIVE/9.4.1",
                   f"RunicArtifex.DynamicData/{PINS['runicartifex.dynamicdata']}",
                   "Runic.DynamicData.Reactive/10.0.0-runic.30", "runic.dynamicdata/10.0.0-runic.5",
                   f"RunicArtifex.ReactiveUI.Validation/{VERSION}", f"ReactiveUI/{PINS['reactiveui']}",
                   f"Runic.ReactiveUI.Validation.Reactive/{VERSION}", "RUNIC.REACTIVEUI.VALIDATION/8.1.0-runic.0.790.17"],
        }
        for reactive, identities in cases.items():
            for identity in identities:
                with self.subTest(reactive=reactive, identity=identity):
                    graph = consumer_graph(reactive)
                    graph["libraries"][identity] = {"type": "package"}
                    with self.assertRaisesRegex(ValueError, "Forbidden dependencies"):
                        VERIFY.verify_graph(graph, reactive, PINS, VERSION)

    def test_binary_generation_mismatch_is_rejected(self):
        for package in ("RunicArtifex.DynamicData", "ReactiveUI", "ReactiveUI.Core", "RunicArtifex.ReactiveUI.Validation"):
            with self.subTest(package=package):
                graph = consumer_graph()
                identity = next(name for name in graph["libraries"] if name.split("/")[0] == package)
                library = graph["libraries"].pop(identity)
                graph["libraries"][f"{package}/1.0.0"] = library
                with self.assertRaisesRegex(ValueError, "must resolve package"):
                    VERIFY.verify_graph(graph, False, PINS, VERSION)

    def test_source_project_cannot_replace_released_dependency(self):
        graph = consumer_graph()
        identity = f"RunicArtifex.DynamicData/{PINS['runicartifex.dynamicdata']}"
        graph["libraries"][identity]["type"] = "project"
        with self.assertRaisesRegex(ValueError, "must resolve package"):
            VERIFY.verify_graph(graph, False, PINS, VERSION)

    def test_library_catalog_does_not_replace_target_resolution(self):
        graph = consumer_graph()
        del graph["targets"]["net10.0"][f"RunicArtifex.DynamicData/{PINS['runicartifex.dynamicdata']}"]
        with self.assertRaisesRegex(ValueError, "Missing"):
            VERIFY.verify_graph(graph, False, PINS, VERSION)

    def test_unexpected_consumer_target_is_rejected(self):
        graph = consumer_graph()
        graph["targets"]["net11.0"] = deepcopy(graph["targets"]["net10.0"])
        with self.assertRaisesRegex(ValueError, "exactly the net10.0"):
            VERIFY.verify_graph(graph, False, PINS, VERSION)
        with self.assertRaisesRegex(ValueError, "exactly the net11.0"):
            VERIFY.verify_graph(consumer_graph(), False, PINS, VERSION, "net11.0")

    def test_package_declaration_must_match_flavor_and_pin(self):
        for replacement in ("DynamicData", "RunicArtifex.DynamicData.Reactive", "Runic.DynamicData", "ReactiveUI.Reactive"):
            metadata = package_metadata()
            dependency = metadata.find("n:metadata/n:dependencies/n:group/n:dependency", VERIFY.NS)
            dependency.set("id", replacement)
            with self.subTest(replacement=replacement), self.assertRaisesRegex(ValueError, "Forbidden dependencies"):
                VERIFY.verify_metadata(metadata, False, PINS)
        metadata = package_metadata()
        metadata.find("n:metadata/n:dependencies/n:group/n:dependency", VERIFY.NS).set("version", "9.0.0")
        with self.assertRaisesRegex(ValueError, "central pin"):
            VERIFY.verify_metadata(metadata, False, PINS)

    def test_package_must_carry_the_upstream_copyright_notice(self):
        for notice in ("Copyright © 2019-2026 ReactiveUI and Contributors", "Copyright (c) Runic Artifex", None):
            with self.subTest(notice=notice):
                metadata = package_metadata()
                element = metadata.find("n:metadata/n:copyright", VERIFY.NS)
                if notice is None:
                    metadata.find("n:metadata", VERIFY.NS).remove(element)
                else:
                    element.text = notice
                with self.assertRaisesRegex(ValueError, "copyright must be"):
                    VERIFY.verify_metadata(metadata, False, PINS)

    def test_legacy_baseline_keeps_its_released_notice_and_single_target(self):
        legacy_pins = {name: version for name, version in PINS.items() if not name.startswith("runicartifex.dynamicdata")}
        legacy_pins.update({"runic.dynamicdata": "10.0.0-runic.5", "runic.dynamicdata.reactive": "10.0.0-runic.5",
                            "reactiveui": "26.0.1", "reactiveui.reactive": "26.0.1"})
        metadata = ET.fromstring('''<package xmlns="http://schemas.microsoft.com/packaging/2013/05/nuspec.xsd">
          <metadata><id>Runic.ReactiveUI.Validation</id><version>8.1.0-runic.0.790.17</version>
            <copyright>Copyright © 2019- 2026 ReactiveUI and Contributors</copyright>
            <dependencies><group targetFramework="net10.0">
              <dependency id="ReactiveUI" version="26.0.1" /><dependency id="Runic.DynamicData" version="10.0.0-runic.5" />
            </group></dependencies>
          </metadata></package>''')
        self.assertEqual(VERIFY.verify_metadata(metadata, False, legacy_pins), "8.1.0-runic.0.790.17")

    def test_validation_and_dynamic_data_families_are_paired(self):
        self.assertEqual(VERIFY.flavor_ids(False), ("RunicArtifex.ReactiveUI.Validation", "RunicArtifex.DynamicData", "ReactiveUI"))
        self.assertEqual(VERIFY.flavor_ids(True, "Runic.DynamicData"),
                         ("Runic.ReactiveUI.Validation.Reactive", "Runic.DynamicData.Reactive", "ReactiveUI.Reactive"))
        self.assertIn("runic.reactiveui.validation", VERIFY.forbidden_ids(False))
        self.assertIn("runicartifex.reactiveui.validation.reactive", VERIFY.forbidden_ids(True, "Runic.DynamicData"))
        legacy = package_metadata()
        legacy.find("n:metadata/n:id", VERIFY.NS).text = "Runic.ReactiveUI.Validation"
        with self.assertRaisesRegex(ValueError, "Expected package ID RunicArtifex.ReactiveUI.Validation"):
            VERIFY.verify_metadata(legacy, False, PINS)

    def test_unexpected_shipped_target_or_package_id_is_rejected(self):
        metadata = package_metadata()
        metadata.find("n:metadata/n:dependencies/n:group", VERIFY.NS).set("targetFramework", "net11.0")
        with self.assertRaisesRegex(ValueError, "one dependency group per target"):
            VERIFY.verify_metadata(metadata, False, PINS)
        with self.assertRaisesRegex(ValueError, "Expected package ID"):
            VERIFY.verify_metadata(package_metadata(True), False, PINS)

    def test_cohort_pins_exactly_one_dynamic_data_family(self):
        self.assertEqual(VERIFY.dynamic_data_family(PINS), "RunicArtifex.DynamicData")
        self.assertNotIn("runic.dynamicdata", PINS)
        self.assertEqual(PINS["runicartifex.dynamicdata"], VERIFY.DEPENDENCIES.CURRENT_VERSION)
        self.assertEqual(PINS["runicartifex.dynamicdata.reactive"], VERIFY.DEPENDENCIES.CURRENT_VERSION)
        for pins in ({**PINS, "runic.dynamicdata": "10.0.0-runic.5", "runic.dynamicdata.reactive": "10.0.0-runic.5"},
                     {key: value for key, value in PINS.items() if key != "runicartifex.dynamicdata.reactive"}):
            with self.subTest(pins=sorted(pins)), self.assertRaisesRegex(ValueError, "exactly one DynamicData"):
                VERIFY.dynamic_data_family(pins)

    def test_central_versions_must_match_the_nuget_org_pins(self):
        VERIFY.DEPENDENCIES.verify_central_pins(Path(__file__).resolve().parent.parent)
        self.assertEqual(VERIFY.verified_dynamic_data_inputs(PINS), VERIFY.DEPENDENCIES.DIGESTS)
        for props in ('<PackageVersion Include="RunicArtifex.DynamicData" Version="10.0.0-runic.30" />'
                      '<PackageVersion Include="RunicArtifex.DynamicData.Reactive" Version="10.0.0-runic.118" />',
                      '<PackageVersion Include="Runic.DynamicData" Version="10.0.0-runic.118" />'
                      '<PackageVersion Include="Runic.DynamicData.Reactive" Version="10.0.0-runic.118" />'):
            with self.subTest(props=props), tempfile.TemporaryDirectory() as temp:
                (Path(temp) / "src").mkdir()
                (Path(temp) / "src/Directory.Packages.props").write_text(f"<Project><ItemGroup>{props}</ItemGroup></Project>")
                with self.assertRaises(ValueError):
                    VERIFY.DEPENDENCIES.verify_central_pins(Path(temp))

    def test_package_must_record_the_clean_checkout_source(self):
        metadata = package_metadata()
        namespace = "{http://schemas.microsoft.com/packaging/2013/05/nuspec.xsd}"
        ET.SubElement(metadata.find(f"{namespace}metadata"), f"{namespace}repository", commit="expected-source")
        VERIFY.verify_repository_source(metadata, "candidate.nupkg", "expected-source")
        with self.assertRaisesRegex(ValueError, "source SHA"):
            VERIFY.verify_repository_source(metadata, "candidate.nupkg", "other-source")

    def test_restored_package_must_bind_its_asset_sha512_and_input_sha256(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            package = root / "package/1.0/package.1.0.nupkg"
            package.parent.mkdir(parents=True)
            with zipfile.ZipFile(package, "w") as archive:
                archive.writestr("lib/net10.0/Package.dll", b"verified DLL")
            extracted = package.parent / "lib/net10.0/Package.dll"
            extracted.parent.mkdir(parents=True)
            extracted.write_bytes(b"verified DLL")
            sha512 = base64.b64encode(hashlib.sha512(package.read_bytes()).digest()).decode()
            assets = {"libraries": {"Package/1.0": {"path": "package/1.0", "sha512": sha512}},
                      "packageFolders": {str(root): {}}}
            VERIFY.verify_restored_bytes(assets, "Package", "1.0", VERIFY.digest(package))
            with self.assertRaisesRegex(ValueError, "bytes"):
                VERIFY.verify_restored_bytes(assets, "Package", "1.0", "different-input-hash")
            assets["libraries"]["Package/1.0"]["sha512"] = "sha512-stale"
            with self.assertRaisesRegex(ValueError, "SHA-512"):
                VERIFY.verify_restored_bytes(assets, "Package", "1.0", VERIFY.digest(package))

    def test_repository_signed_package_binds_nuget_content_hash(self):
        # NuGet.org appends .signature.p7s; NuGet records the hash of the archive without it.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            package = root / "package/1.0/package.1.0.nupkg"
            package.parent.mkdir(parents=True)
            with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("Package.nuspec", "<package />")
                archive.writestr("lib/net10.0/Package.dll", b"verified DLL")
            unsigned = package.read_bytes()
            unsigned_sha512 = base64.b64encode(hashlib.sha512(unsigned).digest()).decode()
            self.assertEqual(VERIFY.nuget_content_hash(package), unsigned_sha512)
            with zipfile.ZipFile(package, "a", zipfile.ZIP_STORED) as archive:
                archive.writestr(VERIFY.SIGNATURE_ENTRY, b"repository signature")
            self.assertNotEqual(package.read_bytes(), unsigned)
            self.assertEqual(VERIFY.nuget_content_hash(package), unsigned_sha512)
            extracted = package.parent / "lib/net10.0/Package.dll"
            extracted.parent.mkdir(parents=True)
            extracted.write_bytes(b"verified DLL")
            assets = {"libraries": {"Package/1.0": {"path": "package/1.0", "sha512": unsigned_sha512}},
                      "packageFolders": {str(root): {}}}
            VERIFY.verify_restored_bytes(assets, "Package", "1.0", VERIFY.digest(package))
            assets["libraries"]["Package/1.0"]["sha512"] = base64.b64encode(hashlib.sha512(package.read_bytes()).digest()).decode()
            with self.assertRaisesRegex(ValueError, "SHA-512"):
                VERIFY.verify_restored_bytes(assets, "Package", "1.0", VERIFY.digest(package))
            with zipfile.ZipFile(package, "a") as archive:
                archive.writestr("late.txt", b"entry after the signature")
            with self.assertRaisesRegex(ValueError, "signature layout"):
                VERIFY.nuget_content_hash(package)

    def test_verified_archive_cannot_hide_a_corrupt_or_missing_extracted_dll(self):
        # This cache is task-owned and isolated: never mutate a shared released package.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / "package/1.0"
            folder.mkdir(parents=True)
            package = folder / "package.1.0.nupkg"
            entries = {"lib/net10.0/Package.dll": b"core DLL",
                       "analyzers/dotnet/roslyn5.9/cs/Package.Generator.dll": b"analyzer DLL"}
            with zipfile.ZipFile(package, "w") as archive:
                for name, content in entries.items():
                    archive.writestr(name, content)
                    extracted = folder / name
                    extracted.parent.mkdir(parents=True, exist_ok=True)
                    extracted.write_bytes(content)
            assets = {"libraries": {"Package/1.0": {"path": "package/1.0", "sha512":
                base64.b64encode(hashlib.sha512(package.read_bytes()).digest()).decode()}},
                "packageFolders": {str(root): {}}}
            expected = VERIFY.digest(package)
            VERIFY.verify_restored_bytes(assets, "Package", "1.0", expected)
            for name, original in entries.items():
                extracted = folder / name
                with self.subTest(entry=name, state="corrupt"):
                    extracted.write_bytes(b"stale extracted bytes")
                    with self.assertRaisesRegex(ValueError, "extracted DLL"):
                        VERIFY.verify_restored_bytes(assets, "Package", "1.0", expected)
                with self.subTest(entry=name, state="missing"):
                    extracted.unlink()
                    with self.assertRaisesRegex(ValueError, "extracted DLL"):
                        VERIFY.verify_restored_bytes(assets, "Package", "1.0", expected)
                extracted.write_bytes(original)
            VERIFY.verify_restored_bytes(assets, "Package", "1.0", expected)

    def test_incomplete_report_replaces_prior_success_and_keeps_partial_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp)
            (output / "results.json").write_text('{"completed": true, "checks": [{"name": "old"}]}')
            report = {"source": "current", "checks": []}
            VERIFY.initialize_report(output, report)
            report["checks"].append({"name": "current-first", "passed": True})
            VERIFY.write_report(output, report)
            actual = json.loads((output / "results.json").read_text())
            self.assertFalse(actual["completed"])
            self.assertEqual(actual["checks"], [{"name": "current-first", "passed": True}])

    def test_each_compiler_band_gets_the_highest_packed_generator_it_supports(self):
        self.assertEqual(VERIFY.expected_analyzer_folder("roslyn5.0"), "roslyn5.0")
        self.assertEqual(VERIFY.expected_analyzer_folder("roslyn5.3"), "roslyn5.0")
        self.assertEqual(VERIFY.expected_analyzer_folder("roslyn5.9"), "roslyn5.9")
        self.assertEqual(VERIFY.expected_analyzer_folder("roslyn5.12"), "roslyn5.9")
        for unsupported in ("roslyn4.14", "", "5.0", "roslyn5"):
            with self.subTest(unsupported=unsupported), self.assertRaises(ValueError):
                VERIFY.expected_analyzer_folder(unsupported)

    def test_package_must_pack_one_generator_per_band_and_nothing_else(self):
        names = [f"analyzers/dotnet/{band}/cs/{VERIFY.GENERATOR}" for band in VERIFY.ANALYZER_FOLDERS]
        VERIFY.verify_package_analyzers(["lib/net10.0/Package.dll", *names])
        for corrupted in (names[:1], names[1:], [*names, "analyzers/dotnet/roslyn4.14/cs/" + VERIFY.GENERATOR],
                          [*names, "analyzers/dotnet/roslyn5.9/cs/Other.dll"]):
            with self.subTest(corrupted=corrupted), self.assertRaises(ValueError):
                VERIFY.verify_package_analyzers(corrupted)

    def test_consumer_compiler_must_receive_the_generator_of_its_band(self):
        def inputs(api, *folders):
            return "\n".join([f"compilerApi|{api}", "analyzer|/sdk/analyzers/Microsoft.CodeAnalysis.NetAnalyzers.dll",
                              *(f"analyzer|/cache/pkg/1.0/analyzers/dotnet/{folder}/cs/{VERIFY.GENERATOR}" for folder in folders)])
        self.assertEqual(VERIFY.verify_compiler_inputs(inputs("roslyn5.0", "roslyn5.0")),
                         {"compilerApi": "roslyn5.0", "analyzerFolder": "roslyn5.0"})
        self.assertEqual(VERIFY.verify_compiler_inputs(inputs("roslyn5.9", "roslyn5.9"))["analyzerFolder"], "roslyn5.9")
        for corrupted in (inputs("roslyn5.0"), inputs("roslyn5.0", "roslyn5.9"), inputs("roslyn5.9", "roslyn5.0"),
                          inputs("roslyn5.9", "roslyn5.0", "roslyn5.9"), inputs("", "roslyn5.0")):
            with self.subTest(corrupted=corrupted), self.assertRaises(ValueError):
                VERIFY.verify_compiler_inputs(corrupted)

    def test_an_older_compiler_must_fail_with_the_actionable_build_error(self):
        error = ("/c/buildTransitive/RunicArtifex.ReactiveUI.Validation.props(23,5): error RUVB001: ReactiveUI.Validation "
                 "needs a C# compiler with Roslyn 5.0 or later (.NET SDK 10.0.100 or later), but this build's compiler is roslyn4.14.")
        VERIFY.verify_unsupported_compiler(1, error)
        for code, text in ((0, error), (1, "Build FAILED."), (1, error + "\nProgram.cs(1,1): error CS0103: missing")):
            with self.subTest(code=code, text=text), self.assertRaises(ValueError):
                VERIFY.verify_unsupported_compiler(code, text)


if __name__ == "__main__":
    unittest.main()
