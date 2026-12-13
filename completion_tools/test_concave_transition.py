"""Regression tests for the two historical trees and the live optical study."""
import unittest

from completion_tools import concave_transition, scope, snapshots


class ConcaveTransitionTests(unittest.TestCase):
    def test_archived_files_replay_both_original_trees(self):
        for key in snapshots.PINNED:
            for row in snapshots.inventory(key)["files"]:
                if row["path"] in snapshots.CONCAVE_FILES:
                    with self.subTest(key=key, path=row["path"]):
                        raw = snapshots.original_bytes(key, row)
                        self.assertEqual(snapshots.git_hash("blob", raw), row["blob"])

    def test_live_and_historical_sources_are_separately_bound(self):
        current = scope.source_files()
        previous, files = concave_transition.check(scope.ROOT, current)
        for name, digests in concave_transition.delta(scope.ROOT)["replaced"].items():
            path = snapshots.CONCAVE_ARCHIVE + "/files/" + name
            self.assertEqual(files[path], previous[name])
            self.assertEqual(current[name], digests["after"])
            self.assertNotEqual(current[name], previous[name])
        for name in ("demos/concave-lab.mjs", "labs/concave/limits_caps.py",
                     "concept_engine/selection_policy.py", "demos/unlisted.mjs"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "inventory or bytes"):
                concave_transition.check(scope.ROOT, {**current, name: "0" * 64})
