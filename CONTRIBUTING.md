# Building the Runic fork

For upstream syncs, the monthly upstream review, urgent ports and releases, follow the
[maintenance policy](docs/maintenance.md). Update the
[fork difference register](docs/fork-differences.md) when adding, changing or
retiring an adaptation. The generated validation surface is described in the
[design](docs/generated-validation-design.md), the
[capability reference](docs/generated-capabilities.md) and the
[migration guide](docs/examples/generated-validation.md); trimming and NativeAOT
in [NativeAOT and generators](docs/aot-and-generators.md).

Use .NET SDK 11.0.100 (pinned in `global.json`) with the .NET 10 runtime (10.0.15,
for example through SDK 10.0.404) beside it, and Python 3. Both libraries and their
test projects target `net10.0` and `net11.0`; `dotnet test` runs both, and
`bash eng/ci/check-dotnet.sh` checks the SDK and both runtimes. On the Runic
desktop, reuse the locked shell with `direnv exec ../runic-sdk <command>` from
the repository root (or `direnv exec ../../runic-sdk <command>` from `src`); it
provides SDK 11.0.100 and SDK 10.0.404.

```sh
cd src
dotnet build ReactiveUI.Validation.slnx -c Release -warnaserror
dotnet test --solution ReactiveUI.Validation.slnx -c Release -- --maximum-parallel-tests 4 --report-trx
dotnet pack ReactiveUI.Validation.slnx -c Release --no-build -o ../artifacts/packages
dotnet run --project examples/Checkout/Checkout.csproj -c Release -f net11.0  # and -f net10.0, and Checkout.Reactive
cd ..
python3 eng/verify-packages.py  # net10.0 and net11.0 consumers of both flavors
python3 eng/verify-packages.py --sdk 10.0.115  # a net10.0 consumer on SDK 10.0.115 (Roslyn 5.0), installed beside the pin as in CI
python3 -B -m unittest discover -s eng -p 'test_verify_*.py'
python3 -B -m unittest discover -s eng/release -p test_release_assets.py
node eng/upstream/test-collect-inventory.mjs
node eng/upstream/test-prepare-review.mjs
node eng/upstream/test-review-issue.mjs
```

Both `RunicArtifex.DynamicData` 11.0.0 flavors restore from NuGet.org
through the package source mapping in `nuget.config`. The two shipping libraries
restore in locked mode from their `packages.lock.json`, which pins every package's
NuGet content hash; the package gates also compare the restored NuGet.org archives
with the SHA-256 pins in `eng/restore-fork-dependencies.py`. To change the cohort,
update `src/Directory.Packages.props`, compute those pins from the downloaded
NuGet.org packages, and refresh the lock files deliberately with
`dotnet restore ReactiveUI.Validation.slnx --force-evaluate` (from `src`), then
review their diff. Restore never uses a sibling checkout. Only the native gate's
released baseline still uses the GitHub-released `Runic.DynamicData`
10.0.0-runic.5 pair; the gate restores it into `artifacts/dependencies` itself
(`python3 eng/restore-fork-dependencies.py --legacy`).

The core solution builds the generator, both libraries for `net10.0` and `net11.0`,
their tests and the checkout example of each flavor:

| Validation package | ReactiveUI package | DynamicData package |
| --- | --- | --- |
| `RunicArtifex.ReactiveUI.Validation` | `ReactiveUI` 28.1.0, `ReactiveUI.Primitives` 10.4.1 | `RunicArtifex.DynamicData` 11.0.0 |
| `RunicArtifex.ReactiveUI.Validation.Reactive` | `ReactiveUI.Reactive` 28.1.0, `ReactiveUI.Primitives.Reactive` 10.4.1 | `RunicArtifex.DynamicData.Reactive` 11.0.0 |

ReactiveUI.Primitives 10.4.1 is the floor: 10.4.0, which ReactiveUI 28.1 asks for,
can run a cancelled scheduled action with a cleared state
([reactiveui/Primitives#285](https://github.com/reactiveui/Primitives/pull/285)).

Keep both shared-source flavors working. The Reactive flavor exposes
`DynamicData.Reactive.IObservableList`; Primitives exposes
`DynamicData.IObservableList`. Review API baseline changes explicitly. Use TUnit
assertions and deterministic scheduling for regressions. Always build before
testing; do not add `--no-build` to test commands.

## Focused tests

TUnit class segments are namespace-qualified, so use a leading wildcard and
check discovery before trusting a run (from `src`):

```sh
dotnet run --project tests/ReactiveUI.Validation.SourceGenerators.Tests/ReactiveUI.Validation.SourceGenerators.Tests.csproj -c Release -- --treenode-filter '/*/*/*CapabilityCompilerHostTests/*' --list-tests
dotnet run --project tests/ReactiveUI.Validation.SourceGenerators.Tests/ReactiveUI.Validation.SourceGenerators.Tests.csproj -c Release -- --treenode-filter '/*/*/*CapabilityCompilerHostTests/*' --report-trx
```

Omitting the leading class wildcard selects zero tests. Verify the executed,
passed and skipped counts in the report; zero discovered or executed tests is
never a pass.

## Package gates

CI runs the steps above on Linux and Windows, plus the strict native and
generated package gates on Linux x64 and Windows x64 against the same Linux
package artifact. Locally, on a matching host:

```sh
python3 eng/verify-native-validation.py --rid linux-x64 --mode all
python3 eng/verify-generated-validation.py --rid linux-x64 --mode all
```

Both gates pack the current clean source unless `--package-feed` is given, keep
warnings as errors, check exact flavor/version graphs and run managed, fully
trimmed and NativeAOT consumers. Gate tooling lives in `eng/` (including
`eng/tools/InspectIl` and `eng/restore-validation-feed.py`).

## Generated call sites

The core packages embed `ReactiveUI.Validation.SourceGenerators.dll` under
`analyzers/dotnet/roslyn5.0/cs` (built by
`ReactiveUI.Validation.SourceGenerators.Roslyn5.0` from the same sources) and
`analyzers/dotnet/roslyn5.9/cs`, plus `buildTransitive` props that add
`ReactiveUI.Validation.Generated` to `InterceptorsNamespaces`. Consumers must keep
those assets and compile with a .NET 10 SDK (10.0.100 or later) and C# 14 or later
(a `net11.0` project's default C# 15 included; an earlier language version gets
`RUVG003`); an older compiler fails the build with `RUVB001`. The test projects and
examples compile `net11.0` with C# 15, so the generated code runs under both. Inspect a consumer's analyzer
inputs and imported props when generation is missing. Normal calls that
are neither intercepted nor matched by a registered typed plan fail at build or
run time; `*Unsafe` methods keep reflection and its warnings.

For generator changes, keep both-flavor compiler and diagnostic tests and inspect
the emitted getters, notification sources, paths and setters. Generated output
must not call expression APIs, `WhenAnyValueUnsafe` or the Unsafe methods, or
assume Binding will process newly emitted calls. Check null/default semantics,
subscription handoff and initial-failure cleanup, replacement, strict matching,
complete custom states and ownership. The safe observable rule/binding files use
classic `this` extensions because of a C# 14 `CS8714` bug; do not restore
extension blocks without reproducing a fixed compiler.

## Scope

`ReactiveUI.Validation.Platforms.slnx` keeps AndroidX projects and desktop
samples; it needs extra workloads and is outside core CI and releases. The old
UWP sample and non-.NET-10 API baselines are retained as upstream history.

The manual release workflow publishes the two core packages to nuget.org, as
[RunicArtifex.ReactiveUI.Validation](https://www.nuget.org/packages/RunicArtifex.ReactiveUI.Validation)
and [RunicArtifex.ReactiveUI.Validation.Reactive](https://www.nuget.org/packages/RunicArtifex.ReactiveUI.Validation.Reactive),
and records release notes in a [GitHub release](https://github.com/Runic-Artifex/ReactiveUI.Validation/releases);
it does not publish under upstream package names (see the
[release guide](eng/release/README.md)). Consume the fork from nuget.org, for
example `dotnet add package RunicArtifex.ReactiveUI.Validation` (add `--prerelease`
for a `-runic.N` build of `main`).
Earlier releases were only GitHub release assets, under the IDs
`Runic.ReactiveUI.Validation` and `Runic.ReactiveUI.Validation.Reactive`.
Preserve upstream MIT licensing and authorship. This fork is maintained for Runic
and will not be proposed upstream.
