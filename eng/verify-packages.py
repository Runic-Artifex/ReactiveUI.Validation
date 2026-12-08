#!/usr/bin/env python3
# Copyright (c) 2026 Runic Artifex. Licensed under the MIT license.
"""Restore and exercise each packed validation flavor in an independent consumer."""

import argparse
import base64
import hashlib
import importlib.util
import json
import re
from pathlib import Path
import subprocess
import shutil
import struct
import tempfile
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parent.parent
NS = {"n": "http://schemas.microsoft.com/packaging/2013/05/nuspec.xsd"}
# Current NuGet.org pair first, then the immutable GitHub-released .5 pair that
# only the released Validation baseline and the historical peer fixture use.
DYNAMIC_DATA_FAMILIES = ("RunicArtifex.DynamicData", "Runic.DynamicData")
# The Validation family each DynamicData family belongs to: current packages ship
# as RunicArtifex.ReactiveUI.Validation on NuGet.org; the released baseline and
# historical fixtures are the GitHub-release-only Runic.ReactiveUI.Validation IDs.
VALIDATION_FAMILIES = dict(zip(DYNAMIC_DATA_FAMILIES,
                               ("RunicArtifex.ReactiveUI.Validation", "Runic.ReactiveUI.Validation")))
SIGNATURE_ENTRY = ".signature.p7s"
GENERATOR = "ReactiveUI.Validation.SourceGenerators.dll"
# The packed generator builds, oldest first. NuGet gives a compiler the highest folder not above its CompilerApiVersion.
ANALYZER_FOLDERS = ("roslyn5.0", "roslyn5.9")
# A compiler API older than every packed folder; the packaged props must stop such a build (RUVB001).
UNSUPPORTED_COMPILER_API = "roslyn4.14"
# Upstream's notice since #1015, without years (D088.7); the release guard requires the same.
COPYRIGHT = "Copyright (c) ReactiveUI and Contributors"
# The shipped library targets, each with its own dependency group. The legacy .5 baseline shipped net10.0 only.
LIBRARY_FRAMEWORKS = ("net10.0", "net11.0")
LEGACY_FRAMEWORKS = ("net10.0",)


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


DEPENDENCIES = module("fork_dependencies", ROOT / "eng/restore-fork-dependencies.py")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dependency_pins(root):
    """Read the repository's explicit released dependency cohort."""
    return {
        node.attrib["Include"].casefold(): node.attrib["Version"]
        for node in ET.parse(root / "src" / "Directory.Packages.props").iter("PackageVersion")
    }


def dynamic_data_family(pins):
    """Return the one DynamicData package family whose flavor pair a cohort pins."""
    families = [family for family in DYNAMIC_DATA_FAMILIES
                if family.casefold() in pins and f"{family}.Reactive".casefold() in pins]
    if len(families) != 1:
        raise ValueError("A dependency cohort must pin exactly one DynamicData package family")
    return families[0]


def consumer_frameworks(sdk):
    """The library targets a consumer SDK can build: a .NET 10 SDK only net10.0, a .NET 11 SDK both."""
    major = int(sdk.split(".", 1)[0])
    frameworks = tuple(framework for framework in LIBRARY_FRAMEWORKS if int(framework[3:].split(".", 1)[0]) <= major)
    if not frameworks:
        raise ValueError(f"SDK {sdk} cannot build any shipped target framework")
    return frameworks


def primitives_ids(reactive, family=DYNAMIC_DATA_FAMILIES[0]):
    """The ReactiveUI.Primitives packages whose floor each current flavor pins (10.4.1 since the ReactiveUI 28 cohort).

    The legacy baseline predates the floor and pins none.
    """
    if family != DYNAMIC_DATA_FAMILIES[0]:
        return ()
    return ("ReactiveUI.Primitives", "ReactiveUI.Primitives.Reactive") if reactive else ("ReactiveUI.Primitives",)


def package_frameworks(family=DYNAMIC_DATA_FAMILIES[0]):
    """The library targets a package of this family ships."""
    return LIBRARY_FRAMEWORKS if family == DYNAMIC_DATA_FAMILIES[0] else LEGACY_FRAMEWORKS


def flavor_ids(reactive, family=DYNAMIC_DATA_FAMILIES[0]):
    """Return the validation, DynamicData and ReactiveUI package identities."""
    suffix = ".Reactive" if reactive else ""
    return tuple(f"{name}{suffix}" for name in (
        VALIDATION_FAMILIES[family], family, "ReactiveUI"))


def forbidden_ids(reactive, family=DYNAMIC_DATA_FAMILIES[0]):
    """Exclude upstream, opposite-flavor and other-family dependencies, regardless of casing."""
    forbidden = {"DynamicData", "DynamicData.Reactive", "ReactiveUI.Validation",
                 "ReactiveUI.Validation.Reactive", *flavor_ids(not reactive, family)}
    for other in DYNAMIC_DATA_FAMILIES:
        if other != family:
            forbidden |= {other, f"{other}.Reactive",
                          VALIDATION_FAMILIES[other], f"{VALIDATION_FAMILIES[other]}.Reactive"}
    if not reactive:
        forbidden.add("System.Reactive")
    return {name.casefold() for name in forbidden}


def verify_metadata(metadata, reactive, pins):
    """Check the shipped identity, target and declared dependency cohort."""
    family = dynamic_data_family(pins)
    package_id, dynamic_data, reactive_ui = flavor_ids(reactive, family)
    actual_id = metadata.findtext("n:metadata/n:id", namespaces=NS)
    if actual_id != package_id:
        raise ValueError(f"Expected package ID {package_id}, got {actual_id}")
    copyright_ = (metadata.findtext("n:metadata/n:copyright", namespaces=NS) or "").strip()
    # The immutable legacy baseline keeps the notice it was released with.
    if family == DYNAMIC_DATA_FAMILIES[0] and copyright_ != COPYRIGHT:
        raise ValueError(f'{package_id} copyright must be "{COPYRIGHT}", got "{copyright_}"')
    version = metadata.findtext("n:metadata/n:version", namespaces=NS)
    # NBGV: a stable version on main (9.0.0), -runic.N on a prerelease line, a commit suffix elsewhere.
    if not version or not re.fullmatch(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?", version):
        raise ValueError(f"Expected a Runic SemVer version, got {version}")
    groups = metadata.findall("n:metadata/n:dependencies/n:group", NS)
    frameworks = package_frameworks(family)
    if sorted(group.get("targetFramework") or "" for group in groups) != list(frameworks):
        raise ValueError(f"{package_id} must declare exactly one dependency group per target: {', '.join(frameworks)}")
    dependencies = metadata.findall("n:metadata/n:dependencies/n:dependency", NS)
    if dependencies:
        raise ValueError(f"{package_id} must declare dependencies inside its target group")
    for group in groups:
        declared = {}
        for dependency in group.findall("n:dependency", NS):
            name = dependency.attrib["id"].casefold()
            if name in declared:
                raise ValueError(f"Duplicate dependency {name} in {package_id}")
            declared[name] = dependency.get("version")
        unexpected = set(declared) & forbidden_ids(reactive, family)
        if unexpected:
            raise ValueError(f"Forbidden dependencies in {package_id}: {sorted(unexpected)}")
        for name in (dynamic_data, reactive_ui, *primitives_ids(reactive, family)):
            expected = pins[name.casefold()]
            if declared.get(name.casefold()) not in (expected, f"[{expected}]"):
                raise ValueError(f"{package_id} must declare {name} at the central pin {expected} for {group.get('targetFramework')}")
    return version


def verify_repository_source(metadata, package, source):
    """Require the packed Validation bytes to identify this clean checkout."""
    repository = metadata.find("n:metadata/n:repository", NS)
    if repository is None or repository.get("commit") != source:
        raise ValueError(f"Packed package must record source SHA {source}: {package}")


def nuget_content_hash(path):
    """Return NuGet's content hash: SHA-512 of the archive without a repository signature.

    NuGet.org appends .signature.p7s as the last entry. NuGet hashes the archive as
    it was before signing, so restore graphs and lock files record that hash.
    """
    data = path.read_bytes()
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
    signed = [entry for entry in entries if entry.filename == SIGNATURE_ENTRY]
    if not signed:
        content = data
    else:
        signature = signed[0]
        end = data.rfind(b"PK\x05\x06")
        fields = struct.unpack("<IHHHHIIH", data[end:end + 22]) if end >= 0 else ()
        if (len(signed) != 1 or entries[-1] is not signature or len(fields) != 8 or fields[1] or fields[2]
                or fields[3] != fields[4] or fields[4] != len(entries) or 0xFFFFFFFF in fields[5:7]
                or any(entry.header_offset >= signature.header_offset for entry in entries[:-1])
                or not signature.header_offset < fields[6] <= end):
            raise ValueError(f"Unsupported NuGet package signature layout: {path}")
        central = data[fields[6]:fields[6] + fields[5]]
        record, starts = 0, []
        while record < len(central):
            starts.append(record)
            name, extra, comment = struct.unpack("<HHH", central[record + 28:record + 34])
            record += 46 + name + extra + comment
        if len(starts) != len(entries) or record != len(central):
            raise ValueError(f"Malformed NuGet package central directory: {path}")
        content = (data[:signature.header_offset] + central[:starts[-1]]
                   + struct.pack("<IHHHHIIH", fields[0], 0, 0, fields[3] - 1, fields[4] - 1,
                                 starts[-1], signature.header_offset, fields[7]) + data[end + 22:])
    return base64.b64encode(hashlib.sha512(content).digest()).decode()


def verify_restored_bytes(assets, package_id, version, expected):
    """Bind restored archives and extracted DLLs to the exact verified input bytes."""
    library = assets["libraries"][f"{package_id}/{version}"]
    relative = Path(library["path"])
    candidates = [Path(base) / relative / f"{package_id.lower()}.{version}.nupkg"
                  for base in assets["packageFolders"]]
    present = [path for path in candidates if path.is_file()]
    if len(present) != 1 or digest(present[0]) != expected:
        raise ValueError(f"Restored {package_id} bytes do not match the verified input package")
    if library.get("sha512") != nuget_content_hash(present[0]):
        raise ValueError(f"Restored {package_id} asset SHA-512 does not bind its package bytes")
    with zipfile.ZipFile(present[0]) as archive:
        dlls = sorted(name for name in archive.namelist() if name.casefold().endswith(".dll"))
        if not dlls:
            raise ValueError(f"Verified {package_id} archive contains no DLL entries")
        for name in dlls:
            extracted = present[0].parent / name
            archived_hash = hashlib.sha256(archive.read(name)).hexdigest()
            if not extracted.is_file() or digest(extracted) != archived_hash:
                raise ValueError(f"Restored {package_id} extracted DLL does not match its verified archive: {name}")


def verified_dynamic_data_inputs(pins):
    """Return the NuGet.org SHA-256 pins of the current DynamicData pair; restore checks the bytes."""
    DEPENDENCIES.verify_central_pins(ROOT)
    for package_id in DEPENDENCIES.DIGESTS:
        if pins.get(package_id.casefold()) != DEPENDENCIES.CURRENT_VERSION:
            raise ValueError(f"{package_id} must use the current immutable DynamicData version")
    return dict(DEPENDENCIES.DIGESTS)


def write_report(output, report):
    (output / "results.json").write_text(json.dumps(report, indent=2) + "\n")


def initialize_report(output, report):
    """Invalidate prior success before any input or toolchain check can fail."""
    report["completed"] = False
    write_report(output, report)


def run(command, log, cwd):
    print(f"Running {' '.join(map(str, command))}", flush=True)
    with log.open("w") as output:
        result = subprocess.run(list(map(str, command)), check=False, cwd=cwd,
                                stdout=output, stderr=subprocess.STDOUT)
    if result.returncode:
        content = log.read_text(errors="replace")
        print(content[-20000:], flush=True)
        raise RuntimeError(f"Command failed ({result.returncode}); full log: {log}")


def roslyn_version(folder):
    match = re.fullmatch(r"roslyn(\d+)\.(\d+)", folder)
    if match is None:
        raise ValueError(f"Unrecognized compiler API version: {folder!r}")
    return int(match[1]), int(match[2])


def expected_analyzer_folder(compiler_api):
    """The folder NuGet selects for a compiler: the highest packed folder not newer than its API version."""
    compatible = [folder for folder in ANALYZER_FOLDERS if roslyn_version(folder) <= roslyn_version(compiler_api)]
    if not compatible:
        raise ValueError(f"No packed generator supports {compiler_api}")
    return max(compatible, key=roslyn_version)


def verify_package_analyzers(names):
    """Each packed folder carries exactly one generator and nothing else is packed under analyzers/."""
    expected = {f"analyzers/dotnet/{folder}/cs/{GENERATOR}" for folder in ANALYZER_FOLDERS}
    actual = [name for name in names if name.startswith("analyzers/") and not name.endswith("/")]
    if sorted(actual) != sorted(expected):
        raise ValueError(f"Packed analyzers must be exactly {sorted(expected)}, found {sorted(actual)}")


def verify_compiler_inputs(text):
    """The consumer's compiler received exactly the generator built for its Roslyn band."""
    records = dict(line.split("|", 1) for line in text.splitlines() if line.strip())
    compiler_api = records.get("compilerApi", "")
    analyzers = [Path(path) for kind, path in (line.split("|", 1) for line in text.splitlines() if line.strip())
                 if kind == "analyzer" and Path(path).name == GENERATOR]
    if len(analyzers) != 1:
        raise ValueError(f"Expected exactly one validation generator input, found {len(analyzers)}")
    expected = expected_analyzer_folder(compiler_api)
    if analyzers[0].parent.parent.name != expected:
        raise ValueError(f"{compiler_api} selected {analyzers[0].parent.parent.name}, expected {expected}")
    return {"compilerApi": compiler_api, "analyzerFolder": expected}


def verify_unsupported_compiler(code, text):
    """An older compiler gets no generator, so the packaged props must fail the build with RUVB001."""
    if code == 0:
        raise ValueError("A compiler older than every packed generator must not build")
    if not re.search(r"error RUVB001: ReactiveUI\.Validation needs a C# compiler with Roslyn 5\.0 or later", text):
        raise ValueError("An older compiler must fail with the actionable RUVB001 error")
    if re.search(r"error (?!RUVB001)[A-Z]+\d+", text):
        raise ValueError("An older compiler must fail only with RUVB001")


def verify_graph(assets, reactive, pins, validation_version, framework="net10.0"):
    """Reject restored graphs that mix package flavors or dependency generations."""
    family = dynamic_data_family(pins)
    package_id, dynamic_data, reactive_ui = flavor_ids(reactive, family)
    libraries = {}
    for identity, library in assets["libraries"].items():
        name, version = identity.rsplit("/", 1)
        name = name.casefold()
        if name in libraries:
            raise ValueError(f"Multiple resolved versions of {name} in {package_id}")
        libraries[name] = (version, library.get("type"))
    unexpected = set(libraries) & forbidden_ids(reactive, family)
    if unexpected:
        raise ValueError(f"Forbidden dependencies in {package_id}: {sorted(unexpected)}")
    expected_packages = {
        package_id.casefold(): validation_version,
        dynamic_data.casefold(): pins[dynamic_data.casefold()],
        reactive_ui.casefold(): pins[reactive_ui.casefold()],
        "reactiveui.core": pins[reactive_ui.casefold()],
        **{name.casefold(): pins[name.casefold()] for name in primitives_ids(reactive, family)},
    }
    for name, version in expected_packages.items():
        if libraries.get(name) != (version, "package"):
            raise ValueError(f"{package_id} must resolve package {name}/{version}")
    targets = assets.get("targets", {})
    if set(targets) != {framework}:
        raise ValueError(f"{package_id} consumer must restore exactly the {framework} target")
    target_ids = {identity.casefold() for identity in targets[framework]}
    for name, version in expected_packages.items():
        if f"{name}/{version}".casefold() not in target_ids:
            raise ValueError(f"Missing {name}/{version} in the {framework} consumer target")


def run_expecting_failure(command, log, cwd):
    print(f"Running {' '.join(map(str, command))} (expected to fail)", flush=True)
    with log.open("w") as output:
        result = subprocess.run(list(map(str, command)), check=False, cwd=cwd,
                                stdout=output, stderr=subprocess.STDOUT)
    return result.returncode, log.read_text(errors="replace")


def main():
    """Verify package metadata, consumer behavior and the restored dependency graph."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk", help="Build the consumers with this installed .NET SDK instead of the global.json pin, "
                                      "for example 10.0.115 for the Roslyn 5.0 band.")
    arguments = parser.parse_args()
    pinned_sdk = json.loads((ROOT / "global.json").read_text())["sdk"]["version"]
    consumer_sdk = arguments.sdk or pinned_sdk
    if not re.fullmatch(r"\d+\.\d+\.\d+", consumer_sdk):
        raise ValueError(f"Invalid SDK version: {consumer_sdk}")
    output = ROOT / "artifacts" / "verification" / (
        "package-smoke" if consumer_sdk == pinned_sdk else f"package-smoke-sdk-{consumer_sdk}")
    output.mkdir(parents=True, exist_ok=True)
    report = {"source": None, "dirty": None, "sdk": None, "consumerSdk": None, "packages": {}, "checks": []}
    initialize_report(output, report)
    pins = dependency_pins(ROOT)
    report.update({"source": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                   "dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip()),
                   # With --sdk the repository's pinned SDK may be absent; the consumers record their own.
                   "sdk": subprocess.check_output(["dotnet", "--version"], cwd=ROOT, text=True).strip()
                          if consumer_sdk == pinned_sdk else None})
    write_report(output, report)
    if report["dirty"]:
        raise ValueError("Package acceptance requires a clean source checkout")
    source = report["source"]
    if consumer_sdk == pinned_sdk and report["sdk"] != pinned_sdk:
        raise ValueError("Pinned SDK is required")
    dynamic_data_hashes = verified_dynamic_data_inputs(pins)
    consumer_targets = consumer_frameworks(consumer_sdk)
    report["consumerFrameworks"] = list(consumer_targets)
    selected = []
    for reactive in (False, True):
        package_id, _, _ = flavor_ids(reactive)
        packages = list((ROOT / "artifacts" / "packages").glob(f"{package_id}.*.nupkg"))
        packages = [p for p in packages if not p.name.startswith(f"{package_id}.Reactive.")]
        if len(packages) != 1:
            raise ValueError(f"Expected exactly one packed {package_id}, found {len(packages)}")
        with zipfile.ZipFile(packages[0]) as archive:
            metadata = ET.fromstring(archive.read(f"{package_id}.nuspec"))
            packed_frameworks = {name.split("/")[1] for name in archive.namelist()
                          if name.startswith("lib/") and name.endswith(".dll")}
            verify_package_analyzers(archive.namelist())
        if packed_frameworks != set(LIBRARY_FRAMEWORKS):
            raise ValueError(f"{package_id} must contain exactly the {', '.join(LIBRARY_FRAMEWORKS)} library assemblies")
        version = verify_metadata(metadata, reactive, pins)
        verify_repository_source(metadata, packages[0], source)
        selected.append((reactive, package_id, version, packages[0], digest(packages[0])))
    if selected[0][2] != selected[1][2]:
        raise ValueError("Packed validation flavors must have the same version")
    cache = output / "packages"
    for reactive, package_id, version, package, package_hash in selected:
        suffix = ".Reactive" if reactive else ""
        dynamic_data = flavor_ids(reactive)[1]
        flavor = "Reactive" if reactive else "Primitives"
        expected_inputs = ((package_id, version, package_hash),
                           (dynamic_data, pins[dynamic_data.casefold()], dynamic_data_hashes[dynamic_data]))
        for input_id, input_version, input_hash in expected_inputs:
            cached = cache / input_id.lower() / input_version
            cached_package = cached / f"{input_id.lower()}.{input_version}.nupkg"
            if cached.exists() and (not cached_package.is_file() or digest(cached_package) != input_hash):
                shutil.rmtree(cached)
        report["packages"][flavor] = {"id": package_id, "version": version, "sha256": package_hash,
                                      "repositoryCommit": source, "dynamicData": {"id": dynamic_data,
                                      "version": pins[dynamic_data.casefold()], "sha256": dynamic_data_hashes[dynamic_data]}}
        write_report(output, report)
        with tempfile.TemporaryDirectory(prefix="work-", dir=output) as temporary:
            folder = Path(temporary)
            (folder / "global.json").write_text(json.dumps(
                {"sdk": {"version": consumer_sdk, "rollForward": "disable", "allowPrerelease": False}}) + "\n")
            selected_sdk = subprocess.check_output(["dotnet", "--version"], cwd=folder, text=True).strip()
            if selected_sdk != consumer_sdk:
                raise ValueError(f"Consumer selected SDK {selected_sdk}, expected {consumer_sdk}")
            report["consumerSdk"] = selected_sdk
            (folder / "nuget.config").write_text(f'''<configuration>
  <packageSources>
    <clear />
    <add key="runic-validation" value="{ROOT / 'artifacts' / 'packages'}" />
    <add key="nuget.org" value="https://api.nuget.org/v3/index.json" />
  </packageSources>
  <packageSourceMapping>
    <packageSource key="runic-validation"><package pattern="{VALIDATION_FAMILIES[DYNAMIC_DATA_FAMILIES[0]]}*" /></packageSource>
    <packageSource key="nuget.org"><package pattern="*" /></packageSource>
  </packageSourceMapping>
</configuration>
''')
            project_text = lambda framework: f'''<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>{framework}</TargetFramework>
    <ImplicitUsings>enable</ImplicitUsings>
    <Nullable>enable</Nullable>
  </PropertyGroup>
  <ItemGroup><PackageReference Include="{package_id}" Version="{version}" /></ItemGroup>
  <Target Name="CaptureValidationCompilerInputs" BeforeTargets="CoreCompile">
    <ItemGroup>
      <_ValidationCompilerInput Include="compilerApi|$(CompilerApiVersion)" />
      <_ValidationCompilerInput Include="@(Analyzer->'analyzer|%(FullPath)')" />
    </ItemGroup>
    <WriteLinesToFile File="$(MSBuildProjectDirectory)/obj/compiler-inputs.txt" Lines="@(_ValidationCompilerInput)" Overwrite="true" />
  </Target>
</Project>
'''
            validation = f"ReactiveUI.Validation{suffix}"
            rx = f"ReactiveUI{suffix}"
            program = f'''using {rx};
using {rx}.Builder;
using {validation}.Components.Abstractions;
using {validation}.Contexts;
using {validation}.Extensions;
using {validation}.Helpers;

namespace Runic.Validation.PackageConsumer;

public static class Program
{{
    public static void Main()
    {{
        RxAppBuilder.CreateReactiveUIBuilder().WithCoreServices().BuildApp();
        using var model = new Model();
        var rule = model.ValidationRule(x => x.Name, name => !string.IsNullOrEmpty(name), "Required");
        DynamicData{suffix}.IObservableList<IValidationComponent> rules = model.ValidationContext.Validations;
        if (rules.Count != 1 || model.ValidationContext.IsValid || !model.HasErrors)
            throw new InvalidOperationException("Expected an invalid empty name");
        model.Name = "Runic";
        if (!model.ValidationContext.IsValid || model.HasErrors)
            throw new InvalidOperationException("Expected validation to react to the property change");
        using var advice = new ValidationContext();
        model.Advice = advice;
        using var adviceRule = model.ValidationRule(advice, x => x.Name, name => name == "Excellent", "Improve the name");
        if (!model.ValidationContext.GetIsValid() || model.HasErrors || advice.GetIsValid())
            throw new InvalidOperationException("Advice must not invalidate the default blocking context");
        model.Name = "";
        if (model.ValidationContext.GetIsValid() || !model.HasErrors)
            throw new InvalidOperationException("Blocking rules must invalidate the default context");
        model.Name = "Runic";

        using var replacement = new Model();
        using var replacementRule = replacement.ValidationRule(x => x.Name, name => !string.IsNullOrEmpty(name), "Required");
        using var replacementAdvice = new ValidationContext();
        using var emptyAdvice = new ValidationContext();
        replacement.Advice = replacementAdvice;
        using var replacementAdviceRule = replacement.ValidationRule(
            replacementAdvice, x => x.Name, name => name == "Excellent", "Replacement advice");
        var view = new ModelView {{ ViewModel = model }};
        var stateValues = new List<bool>();
        var projections = new List<ValidationProjection>();
        using var stateBinding = view.BindValidationState(
            model, x => x.Name, states => states.All(state => state.IsValid), stateValues.Add, true);
        using var contextBinding = view.BindValidationContext(
            model, x => x.Advice, state => projections.Add(new ValidationProjection(state.IsValid, state.Text.ToSingleLine())));
        if (!stateValues[^1] || projections[^1].IsValid || projections[^1].Text != "Improve the name")
            throw new InvalidOperationException("Expected typed blocking validity and a separate advice projection");

        view.ViewModel = replacement;
        if (stateValues[^1] || projections[^1].Text != "Replacement advice")
            throw new InvalidOperationException("Bindings must switch to the replacement model");
        var stateCount = stateValues.Count;
        var contextCount = projections.Count;
        model.Name = "Excellent";
        if (stateValues.Count != stateCount || projections.Count != contextCount)
            throw new InvalidOperationException("Detached model must not update either binding");
        replacement.Name = "Runic";
        if (!stateValues[^1] || projections[^1].IsValid)
            throw new InvalidOperationException("Replacement blocking rules and advice must remain independent");

        replacement.Advice = emptyAdvice;
        if (!projections[^1].IsValid || projections[^1].Text.Length != 0)
            throw new InvalidOperationException("Empty replacement context must clear the projection");
        contextCount = projections.Count;
        replacement.Name = "Excellent";
        if (projections.Count != contextCount)
            throw new InvalidOperationException("Detached advice context must not update the projection");
        view.ViewModel = null;
        if (!stateValues[^1] || !projections[^1].IsValid || projections[^1].Text.Length != 0)
            throw new InvalidOperationException("Null model must produce the documented empty selections");
        stateCount = stateValues.Count;
        contextCount = projections.Count;
        replacement.Name = "";
        if (stateValues.Count != stateCount || projections.Count != contextCount)
            throw new InvalidOperationException("Null model must detach both subscriptions");

        view.ViewModel = replacement;
        stateBinding.Dispose();
        stateBinding.Dispose();
        contextBinding.Dispose();
        contextBinding.Dispose();
        stateCount = stateValues.Count;
        contextCount = projections.Count;
        replacement.Name = "Runic";
        replacement.Advice = replacementAdvice;
        if (stateValues.Count != stateCount || projections.Count != contextCount)
            throw new InvalidOperationException("Disposed bindings must stop projection updates");
        if (replacementAdvice.Validations.Count != 1 || replacementAdvice.IsDisposed || emptyAdvice.IsDisposed)
            throw new InvalidOperationException("Bindings must not own selected contexts or rules");

        model.Advice = emptyAdvice;
        adviceRule.Dispose();
        if (advice.Validations.Count != 0 || replacementAdvice.Validations.Count != 1)
            throw new InvalidOperationException("Helper removal must use its original explicit context");
        rule.Dispose();
        if (rules.Count != 0 || !model.ValidationContext.IsValid)
            throw new InvalidOperationException("Expected disposal to remove the default validation rule");
        Console.WriteLine("{package_id}: package consumer passed (default, explicit context and typed projections)");
    }}
}}

public sealed record ValidationProjection(bool IsValid, string Text);

public sealed class Model : ReactiveValidationObject
{{
    private string _name = "";
    private IValidationContext? _advice;

    public string Name
    {{
        get => _name;
        set => this.RaiseAndSetIfChanged(ref _name, value);
    }}

    public IValidationContext? Advice
    {{
        get => _advice;
        set => this.RaiseAndSetIfChanged(ref _advice, value);
    }}
}}

public sealed class ModelView : ReactiveObject, IViewFor<Model>
{{
    private Model? _viewModel;

    public Model? ViewModel
    {{
        get => _viewModel;
        set => this.RaiseAndSetIfChanged(ref _viewModel, value);
    }}

    object? IViewFor.ViewModel
    {{
        get => ViewModel;
        set => ViewModel = (Model?)value;
    }}
}}
'''
            config = folder / "nuget.config"
            projects = {}
            # One consumer per target the SDK can build: the pinned .NET 11 SDK runs net10.0 and net11.0,
            # an older SDK band (--sdk 10.0.115) runs net10.0.
            for framework in consumer_targets:
                directory = folder / framework
                directory.mkdir()
                project = projects[framework] = directory / "Smoke.csproj"
                project.write_text(project_text(framework))
                (directory / "Program.cs").write_text(program)
                label = f"{flavor}-{framework}"
                run(["dotnet", "restore", str(project), "--configfile", str(config),
                     f"-p:RestorePackagesPath={cache}"], output / f"{label}.restore.log", folder)
                assets = json.loads((directory / "obj" / "project.assets.json").read_text())
                (output / f"{label}.graph.json").write_text(json.dumps(assets, indent=2) + "\n")
                verify_graph(assets, reactive, pins, version, framework)
                for input_id, input_version, input_hash in expected_inputs:
                    verify_restored_bytes(assets, input_id, input_version, input_hash)
                run(["dotnet", "run", "--project", str(project), "--no-restore", "-c", "Release",
                     f"-p:RestorePackagesPath={cache}"], output / f"{label}.runtime.log", folder)
                if re.search(r"warning (?:CS8032|CS9057|CS8784|CS8785)\b", (output / f"{label}.runtime.log").read_text(errors="replace")):
                    raise ValueError("The consumer's compiler could not load or run the validation generator")
                compiler = verify_compiler_inputs((directory / "obj" / "compiler-inputs.txt").read_text(encoding="utf-8-sig"))
                report["checks"].append({"name": f"{flavor}-managed-{framework}", "passed": True,
                                         "framework": framework, **compiler})
                write_report(output, report)
            code, text = run_expecting_failure(
                ["dotnet", "build", str(projects[consumer_targets[0]]), "--no-restore", "-c", "Release", "--no-incremental",
                 f"-p:RestorePackagesPath={cache}", f"-p:CompilerApiVersion={UNSUPPORTED_COMPILER_API}"],
                output / f"{flavor}.unsupported-compiler.log", folder)
            verify_unsupported_compiler(code, text)
            report["checks"].append({"name": f"{flavor}-unsupported-compiler", "passed": True,
                                     "compilerApi": UNSUPPORTED_COMPILER_API, "error": "RUVB001"})
            write_report(output, report)
    report["completed"] = True
    write_report(output, report)



if __name__ == "__main__":
    main()
