# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""characterize.py gives the committed stand characterisation (twin/data/characterization/) byte for byte."""
import json
import pathlib
import tempfile
import unittest

import characterize

DATA = pathlib.Path(__file__).resolve().parents[2] / "twin" / "data" / "characterization"


class Characterisation(unittest.TestCase):
    def test_regenerating_gives_the_committed_files(self):
        committed = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(characterize.main(["--out", tmp,
                                                "--source-commit", committed["generator_source_commit"]]), 0)
            regenerated = json.loads((pathlib.Path(tmp) / "manifest.json").read_text(encoding="utf-8"))
            # The recordings, not the manifest: its "recorded_on" names the reference model's version, which also
            # hashes generate.py, changed since (seed and retry, verification plan §8) without touching the physics.
            self.assertEqual(regenerated["files"], committed["files"])


if __name__ == "__main__":
    unittest.main()
