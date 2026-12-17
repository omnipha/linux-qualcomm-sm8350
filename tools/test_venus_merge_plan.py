#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Verify Documentation/xiaomi-venus/MERGE-PLAN.md Section 8 consistency (#95)."""

import os
import re
import subprocess
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
VENUS_DOC = os.path.join(REPO_ROOT, "Documentation", "xiaomi-venus")
MERGE_PLAN = os.path.join(VENUS_DOC, "MERGE-PLAN.md")
ROOTFS_BUILD = os.path.join(VENUS_DOC, "build-venus-rootfs.sh")
ROOTFS_SYNC = os.path.join(VENUS_DOC, "venus-rootfs-sync")


class VenusMergePlanTest(unittest.TestCase):
    def test_section8_table_and_commands_cover_all_21_prs_consistently(self) -> None:
        with open(MERGE_PLAN, encoding="utf-8") as f:
            text = f.read()

        sec8 = text.split("## 8.", 1)[1]
        table_rows = re.findall(
            r"^\|\s*W[123]-\d+\s*\|\s*\[#(\d+)\]\([^)]+\)\s*\|\s*[^|]+\|\s*`([^`]+)`\s*\|\s*([^|]+)\|",
            sec8,
            flags=re.M,
        )
        self.assertEqual(len(table_rows), 21)

        table_map = {int(pr): branch for pr, branch, _ in table_rows}
        self.assertEqual(len(table_map), 21)

        cmd_entries = re.findall(r'"(\d+):([^"]+)"', sec8)
        wave2_cmd = re.findall(r"merge_venus_pr\s+(\d+)\s+(\S+)", sec8)
        cmd_map = {}
        for pr_s, br in cmd_entries + wave2_cmd:
            if pr_s.isdigit():
                cmd_map[int(pr_s)] = br
        # #84 is closed as superseded after #113 (Case B).
        close_84 = re.search(r"gh pr close 84\b", sec8)
        self.assertIsNotNone(close_84)

        for pr, br in cmd_map.items():
            self.assertIn(pr, table_map)
            self.assertEqual(table_map[pr], br)
        expected_exec = set(table_map) - {84}
        self.assertEqual(set(cmd_map), expected_exec)

    def test_rootfs_scripts_satisfy_shell_and_loop_invariants(self) -> None:
        subprocess.run(["bash", "-n", ROOTFS_BUILD], check=True)
        subprocess.run(["sh", "-n", ROOTFS_SYNC], check=True)
        with open(ROOTFS_BUILD, encoding="utf-8") as f:
            build_src = f.read()
        self.assertRegex(build_src, r"for required in \\\n(?:[^\n]*\\\n)+[^\n]*; do\n")


if __name__ == "__main__":
    unittest.main()
