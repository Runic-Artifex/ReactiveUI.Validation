# Maintaining the Runic ReactiveUI.Validation fork

This policy follows the [Runic DynamicData maintenance policy](https://github.com/Runic-Artifex/DynamicData/blob/main/docs/maintenance.md),
adapted to this repository. The [fork difference register](fork-differences.md)
lists the adaptations and regressions to preserve; the
[upstream assessment](upstream/README.md) summarizes upstream issues and PRs.

## Repository and integration ownership

Runic `main` on `origin` is the maintained integration branch. It was forked from upstream
[`cde3062`](https://github.com/reactiveui/ReactiveUI.Validation/commit/cde3062937752abeb4216a92c15f5b3b37be9a34)
and last merged upstream at
[`5d0a1eb`](https://github.com/reactiveui/ReactiveUI.Validation/commit/5d0a1eb8d38ff958e6dbc06fc34bca643c38118d)
(the 2026-12 sync, [#23](https://github.com/Runic-Artifex/ReactiveUI.Validation/issues/23)).
Start work from fetched `origin/main`; a local `main` may be behind. Topic
branches carry small logical changes with their regressions.

One integration owner pins inputs, orders dependent topics, reviews conflicts and
verification, and integrates and releases the result. Keep existing Runic and
upstream history. Monthly syncs use real merges preserving both parents; do not
squash syncs, rebase away upstream ancestry or replace the fork with a submodule
wrapper. Preserve MIT licensing and original authorship. This workflow sends no
issues, PRs, comments or contributions upstream.

## Monthly upstream review

The [upstream review workflow](../.github/workflows/upstream-review.yml) runs on
the first of each month and on demand (optionally pinned to an upstream SHA). It
collects the upstream issue/PR inventory with the [eng/upstream](../eng/upstream)
scripts, compares it with the previous `upstream-review` issue (for the first
review, with the fork's upstream baseline: the newest upstream merge, otherwise
the inherited merge base `cde3062`), uploads `inventory.json`, `manifest.json`
and `summary.md` as the `upstream-review-YYYY-MM-<run>` workflow artifact, and
opens or updates the `Upstream review YYYY-MM` issue with the summary. It
commits nothing, pushes no branches and never merges upstream; the inventory is
never committed. Read the issue, file or update fork issues for upstream work
worth adopting, sync if warranted, then close the issue. Review sooner for
urgent correctness or security fixes. The workflow's fixtures run in CI:

```sh
node eng/upstream/test-collect-inventory.mjs
node eng/upstream/test-prepare-review.mjs
node eng/upstream/test-review-issue.mjs
```

To sync:

1. Fetch `origin` and `upstream`. Start from `origin/main` in a clean checkout or
   worktree.
2. Inspect upstream commits since the baseline (listed in the review issue),
   including changes already ported selectively, and pick one upstream commit.
3. Create `sync/upstream/YYYY-MM` from the Runic base and merge the pinned commit
   with a real merge. Review clean merges as well as conflicts: an upstream build
   change can silently restore targets, package IDs, namespaces or workflows.
4. Put behavioral adaptations in logical topic commits with focused regressions.
   Update the register when a difference is added, changed or retired. Preserve
   both flavors and their `net10.0` and `net11.0` API baselines.
5. Run the gates below. Record the inputs, accepted/deferred changes, conflict
   decisions and verification in the sync PR description.
6. Integrate the tested branch into `main` without squashing. If `main` moved,
   merge it into the sync branch and rerun affected checks. Remove task-owned
   branches and worktrees afterwards.

```sh
git fetch origin main
git fetch upstream
runic_base=$(git rev-parse origin/main)
upstream_commit=$(git rev-parse upstream/main)
git switch -c sync/upstream/2026-10 "$runic_base"
git merge --no-ff --no-commit "$upstream_commit"
# Review and adapt the tree before recording the merge and follow-up commits.
```

If the chosen upstream SHA is already an ancestor of the Runic base, record a
no-change review instead of manufacturing a merge. Check ancestry with
`git merge-base --is-ancestor <upstream-sha> <sync-sha>`. A selective port is
not a full sync.

## Coupled dependency updates

Validation consumes **released packages**, not a DynamicData checkout. The cohort
is ReactiveUI/ReactiveUI.Reactive 28.1.0 (ReactiveUI.Binding 12.2.0, ReactiveUI.SourceGenerators
7.2.0, Splat 22.1.1) with ReactiveUI.Primitives/ReactiveUI.Primitives.Reactive 10.4.1 as the
floor and RunicArtifex.DynamicData/RunicArtifex.DynamicData.Reactive
[11.0.0](https://www.nuget.org/packages/RunicArtifex.DynamicData/11.0.0)
(DynamicData fork commit `ed61abd3ab716dd2af8c51b11ef8b9246d979ee7`, also the
[GitHub release](https://github.com/Runic-Artifex/DynamicData/releases/tag/v11.0.0))
on `net10.0` and `net11.0`, pinned in [src/Directory.Packages.props](../src/Directory.Packages.props)
and restored from NuGet.org. The generator's producer profiles follow the
ReactiveUI.SourceGenerators and ReactiveUI.Binding versions of the cohort
([ProducerProfiles.md](../src/ReactiveUI.Validation.SourceGenerators/Producers/ProducerProfiles.md));
recheck them with the generator tests whenever ReactiveUI moves.

When DynamicData changes, publish its tested pair to NuGet.org first, then update
both Validation pins together with the SHA-256 pins in
[eng/restore-fork-dependencies.py](../eng/restore-fork-dependencies.py), computed
from the downloaded NuGet.org packages, and refresh the shipping libraries'
`packages.lock.json` with `dotnet restore ReactiveUI.Validation.slnx --force-evaluate`.
Review the lock diff and verify packaged consumers. NuGet.org adds a repository
signature, so its archives hash differently from the GitHub release assets; the
lock files hold NuGet's content hash, which excludes that signature. Never replace
hashes just to silence a checksum failure. The native gate separately restores the
immutable, GitHub-only `Runic.DynamicData` `.5` pair for its released Validation
baseline.

Keep ReactiveUI flavors on a compatible generation with their DynamicData
namespaces and schedulers. No upstream `DynamicData` package may enter either
consumer graph, and Primitives consumers must stay free of System.Reactive.
Renovate proposals are inputs only: NuGet automation does not update the
SHA-256 pins or prove cohort compatibility. SDK, runtime, platform and
major ReactiveUI upgrades are support-policy decisions, not side effects of a
merge; the ReactiveUI 28 cohort and `net11.0` were adopted on 2026-12-07 (D088.5,
D088.7).

## Urgent fixes and conflicts

An urgent fix may be ported ahead of the monthly merge: pin the source, use
`git cherry-pick -x` where possible or cite the source, and add a regression and
register entry. At the next merge, remove redundant adaptation only after
equivalent behavior is verified; keep the regression.

Separate mechanical edits, public contracts and behavioral fixes. Translate
upstream tests to awaited TUnit assertions. Pin initial emissions, membership,
paths, replacement/null behavior, scheduling and disposal when touching those
areas. Use rerere with automatic staging disabled and review reused resolutions:

```sh
git config --local rerere.enabled true
git config --local rerere.autoupdate false
git rerere diff
```

## Validation and development environment

Follow [CONTRIBUTING](../CONTRIBUTING.md), [global.json](../global.json) and CI.
On the Runic NixOS desktop, read `../runic-sdk/.envrc` and `flake.nix`, check
`direnv status`, and reuse the locked shell. From the repository root:

```sh
cd src
direnv exec ../../runic-sdk dotnet build ReactiveUI.Validation.slnx -c Release -warnaserror
direnv exec ../../runic-sdk dotnet test --solution ReactiveUI.Validation.slnx -c Release -- --maximum-parallel-tests 4 --report-trx
direnv exec ../../runic-sdk dotnet pack ReactiveUI.Validation.slnx -c Release --no-build -o ../artifacts/packages
cd ..
direnv exec ../runic-sdk python3 eng/verify-packages.py
direnv exec ../runic-sdk python3 -B -m unittest discover -s eng -p 'test_verify_*.py'
```

Build before testing; never use `--no-build` for tests. Packing with `--no-build`
is only valid after building the same source. Review the
[Primitives](../src/ReactiveUI.Validation/PublicAPI/net10.0/PublicAPI.txt) and
[Reactive](../src/ReactiveUI.Validation.Reactive/PublicAPI/net10.0/PublicAPI.txt)
baselines (and their identical `net11.0` copies) for intentional changes; do not
regenerate them to accept drift.

Focused test runs must check discovery and a minimum executed count, not just
the exit code; zero discovered or executed tests is never a pass. TUnit class
segments are namespace-qualified, so filter with a leading wildcard such as
`--treenode-filter '/*/*/*CapabilityCompilerHostTests/*'` (see
[CONTRIBUTING](../CONTRIBUTING.md)).

The generator test host keeps producer and fixture assemblies loaded for the
process lifetime in noncollectible load contexts, caching only assemblies from
exact verified package/path/content cohorts. Each test still creates fresh
generators and drivers, and each executed fixture gets its own context so edited
compilations run their current bytes. This mirrors the
[Roslyn analyzer loader's lifetime](https://github.com/dotnet/roslyn/blob/35d9211b841e7613c1d2f8f5af6d628ace696c4c/src/Compilers/Core/Portable/DiagnosticAnalyzer/AnalyzerAssemblyLoader.Core.cs#L179)
and avoids collectible unloading under the locked CLR, which contains a
[generic dispatch cache defect](https://github.com/dotnet/runtime/pull/132859).

`verify-packages.py` expects exactly one current package per flavor in
`artifacts/packages`; move or remove older outputs before packing a new version.
All package gates use an isolated NuGet configuration and gate-owned cache,
verify restored graphs and bytes before running consumers, invalidate earlier
success before their own checks, and keep failure logs. A cached package with the
same ID and version is not proof that the selected bytes were exercised.

[CI](../.github/workflows/ci-build.yml) builds, tests, runs the examples, packs
and verifies consumers on Linux and Windows. The
[native workflow](../.github/workflows/native-validation.yml) runs the
[native gate](../eng/verify-native-validation.py) and the
[generated gate](../eng/verify-generated-validation.py) on Linux x64 and Windows
x64 against the same Linux package artifact (see
[NativeAOT and generators](aot-and-generators.md)). Require green CI at the
tested revision before integration or release. Push triggers cover `main` and
`runic/**`, not `sync/**`; dispatch sync branches explicitly and confirm the
run's head SHA:

```sh
git push -u origin sync/upstream/2026-10
gh workflow run ci-build.yml --repo Runic-Artifex/ReactiveUI.Validation --ref sync/upstream/2026-10
```

AndroidX and samples stay in [the platform solution](../src/ReactiveUI.Validation.Platforms.slnx)
outside core CI and releases. Check storage before large matrices, use
conservative concurrency and remove only task-owned disposable artifacts.

## Generated and Unsafe API boundary

Preserve [RUV-018](fork-differences.md#runtime-contracts) in merges: supported
normal calls use generated direct operations or typed/registered plans, and the
`*Unsafe` methods own reflection with accurate `RequiresUnreferencedCode`.
Unintercepted, unregistered normal calls must keep failing actionably; never
restore a hidden reflection fallback. Recognize `ValidationRuntimeDispatchAttribute`
without weakening the final ordinary-call checks.

Both core packages must carry the same analyzer DLL and their flavor-named
`buildTransitive` props. For generator changes, keep both-flavor compiler and
diagnostic tests, inspect emitted getters, notification sources, paths and
setters, and check that generated output never calls expression APIs,
`WhenAnyValueUnsafe` or Unsafe methods, or relies on Binding to rewrite emitted
calls. The generated gate must pass managed, trimmed and native on each claimed
host. The [capability reference](generated-capabilities.md) maps each capability
to its tests and gate cases; update it with the behavior.

The safe observable rule/binding files use classic `this` extensions because the
locked C# 14 compiler's synthesized static bridge reports `CS8714`; their narrow
SST1703 exception records that. Do not restore extension blocks without
reproducing a fixed compiler. This boundary does not authorize dependency updates.

## Releases and retirement

Release a tested source commit under a unique version and tag. Nerdbank.GitVersioning
reads [version.json](../version.json). A prerelease line such as
`9.0-runic.{height}` makes `main` produce `9.0.0-runic.1`, `9.0.0-runic.2`, ... and
other branches add a commit suffix. This matches the DynamicData fork. Change the
major/minor in `version.json` for a new line; the height then restarts. A stable
release sets the exact version (`9.0.0`) for the one release commit, and the next
commit moves `main` to the next prerelease line (`9.1-runic.{height}` after
`9.0.0`), so later pushes never produce the released version again. `9.0.0` was
the first stable release and `9.0.1` a fix release made the same way (exact
version for one commit, then back to `9.1-runic.{height}`); `main` now produces `9.1.0-runic.N`.
The ReactiveUI 28 and `net10.0;net11.0` line is the next major: its release PR sets
`10.0.0` exactly, as the DynamicData fork did for `11.0.0`, and `main` then returns to
`10.1-runic.{height}`. Since the 2026-12 sync the release guard accepts only major 10,
so a `9.1.0-runic.N` built on the new cohort cannot be published. Releases are tagged `v<version>`; the older
`runic-v8.1.0-runic.0.*` releases are historical.

The [release workflow](../.github/workflows/release.yml) promotes the exact Linux
`RunicArtifex.ReactiveUI.Validation` and `RunicArtifex.ReactiveUI.Validation.Reactive`
pair from the latest successful trusted Build of the current `main` SHA, after
checking its completed core, native and generated reports, source, cohort,
attribution and hashes. It creates a GitHub release (a prerelease for `-runic.N` versions) with those assets
and the release notes, then pushes the pair to nuget.org with trusted publishing
from the protected `nuget` environment, and finally waits up to an hour until
nuget.org lists both versions. Earlier releases were GitHub release assets only,
under the IDs `Runic.ReactiveUI.Validation` and `Runic.ReactiveUI.Validation.Reactive`;
the native gate still consumes the released `8.1.0-runic.0.790.17` pair under
those legacy IDs as its baseline. AndroidX packages are not released.

1. Wait for a green Build run (and the native workflow) of the `main` commit.
2. Run **Package release** on `main` with `dry-run` checked (the default). It
   verifies the Build evidence and runs every check, including keyless nuget.org
   lookups for the package globs, ID ownership, dependencies and already
   published versions, without creating the release or pushing.
3. Run it again with `dry-run` unchecked and approve the `nuget` environment.
4. Wait for the `indexed` job before depending on the new version.

If the `nuget` job fails, use **Re-run failed jobs** in the same run; it skips
versions nuget.org already has with identical contents and refuses changed ones.
See the [release guide](../eng/release/README.md#retries) for retries and for the
one-time [nuget.org account setup](../eng/release/README.md#nugetorg-account-setup):
the trusted publishing policy for `Runic-Artifex`/`ReactiveUI.Validation`, workflow
`release.yml`, environment `nuget`, glob `RunicArtifex.*`; the `NUGET_USER`
repository variable; and the `nuget` environment, limited to `main` with required
reviewers. Keep [`nuget-policy.json`](../eng/release/nuget-policy.json) in step
with the nuget.org policy.

Keep the `RunicArtifex.ReactiveUI.Validation` and `RunicArtifex.ReactiveUI.Validation.Reactive`
IDs, namespaces, licensing and attribution. Release notes record the source SHA,
dependency cohort, verification and known limitations. Published versions, tags,
assets and nuget.org packages are immutable: never retag or replace assets;
corrections get a new version. Publication refuses an existing tag/release,
uploads to a draft, re-downloads and compares both assets with the accepted
bytes, then creates the tag at the tested SHA. A failed verification leaves the
draft for deliberate recovery.

A documentation-only commit still moves `main` to a new SHA, and the release
guard requires a successful Build for that exact SHA; dispatch it with
`gh workflow run ci-build.yml --repo Runic-Artifex/ReactiveUI.Validation --ref main`.

Retire a register entry only when its condition is met: record the replacement
or policy decision and verification, and keep the ID with `retired` status.
