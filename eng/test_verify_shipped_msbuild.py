#!/usr/bin/env python3
# Copyright (c) 2026 Runic Artifex. Licensed under the MIT license.
"""Source check for MSBuild syntax that only newer SDKs accept in the shipped props and targets.

MSBuild 18.0 (every .NET SDK 10.0.1xx) rejects whitespace around a chained item
transform arrow, ``@(X->'%(M)' -> Distinct())``, with MSB4095; MSBuild 18.9
accepts it. The pinned CI SDK cannot catch that, so every ``->`` inside an item
list expression of a shipped ``build``/``buildTransitive`` file must be written
without surrounding whitespace (issue #18).
"""

from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parent.parent
ARROW = r"(?:->|-&gt;)"
SPACED_ARROW = re.compile(rf"\s{ARROW}|{ARROW}\s")
QUOTED = re.compile(r"'[^']*'")
ITEM_EXPRESSION =re.compile(r"@\((?:[^()']|'[^']*'|\([^()]*\))*\)")


def shipped_msbuild_files(root=ROOT):
    """Every tracked .props/.targets file under a build or buildTransitive folder."""
    names = subprocess.check_output(["git", "ls-files", "-z", "--", "*.props", "*.targets"],
                                    cwd=root, text=True).split("\0")
    return [root / name for name in names
            if name and {"build", "buildTransitive"} & set(Path(name).parts[:-1])]


def spaced_transforms(text):
    """(line, expression) for each item list expression with whitespace around an arrow."""
    findings = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in ITEM_EXPRESSION.finditer(line):
            # Quoted transform text is literal output, not an arrow of the expression.
            if SPACED_ARROW.search(QUOTED.sub("''", match.group(0))):
                findings.append((number, match.group(0)))
    return findings


class ShippedMsBuildSyntaxTests(unittest.TestCase):
    def test_the_check_covers_the_packaged_props(self):
        files = {path.relative_to(ROOT).as_posix() for path in shipped_msbuild_files()}
        self.assertIn("src/ReactiveUI.Validation.SourceGenerators/buildTransitive/RunicArtifex.ReactiveUI.Validation.props",
                      files)

    def test_shipped_item_transforms_have_no_spaced_arrows(self):
        for path in shipped_msbuild_files():
            with self.subTest(path=path.relative_to(ROOT).as_posix()):
                self.assertEqual(spaced_transforms(path.read_text(encoding="utf-8")), [],
                                 "MSBuild 18.0 (SDK 10.0.1xx) fails with MSB4095; write X->'%(M)'->Distinct()")

    def test_spaced_arrows_are_detected(self):
        rejected = ["<P>@(_Producer-&gt;'%(ResolvedVersion)' -&gt; Distinct())</P>",
                    "<P>@(_Producer->'%(ResolvedVersion)'-> Distinct())</P>",
                    "<P>@(_Producer -> '%(ResolvedVersion)')</P>",
                    "<P>@(_Producer-&gt;'%(ResolvedVersion)'\t-&gt;Distinct(), ';')</P>"]
        for text in rejected:
            with self.subTest(text=text):
                self.assertEqual(len(spaced_transforms(text)), 1)

    def test_compact_arrows_and_text_outside_item_lists_are_accepted(self):
        accepted = ["<P>@(_Producer-&gt;'%(ResolvedVersion)'-&gt;Distinct())</P>",
                    "<P>@(_Producer->'%(Filename) -> %(Extension)')</P>",
                    "<!-- a -> b --><P>$(A) -> $(B)</P>",
                    "<P>@(Analyzer)</P>"]
        for text in accepted:
            with self.subTest(text=text):
                self.assertEqual(spaced_transforms(text), [])


if __name__ == "__main__":
    unittest.main()
