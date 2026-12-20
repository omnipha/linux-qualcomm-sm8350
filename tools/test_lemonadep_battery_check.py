#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Unit tests for tools/lemonadep_battery_check.py."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parent / "lemonadep_battery_check.py"


class BatteryCheckTest(unittest.TestCase):
    def _write_tree(self, root: Path, values: dict[str, str]) -> tuple[Path, Path]:
        bq = root / "bq28z610-0"
        usb = root / "qcom-battmgr-usb"
        bq.mkdir()
        usb.mkdir()
        defaults = {
            "status": "Charging",
            "health": "Good",
            "capacity_level": "Normal",
            "capacity": "6",
            "charge_now": "64000",
            "charge_full": "1272000",
            "charge_full_design": "2220000",
            "voltage_now": "7920000",
            "current_now": "300000",
            "temp": "299",
            "cycle_count": "1892",
            "time_to_full_now": "15240",
        }
        defaults.update(values)
        for k, v in defaults.items():
            (bq / k).write_text(v + "\n", encoding="ascii")
        (usb / "online").write_text("1\n", encoding="ascii")
        return bq, usb

    def _run(self, bq: Path, usb: Path, *extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(TOOL), "--bq-path", str(bq), "--usb-path", str(usb), *extra],
            text=True,
            capture_output=True,
            check=False,
        )

    def test_healthy_single_sample(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bq, usb = self._write_tree(Path(tmp), {})
            res = self._run(bq, usb, "--samples", "1", "--interval", "0", "--max-vdiff-mv", "10000")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("SUMMARY:", res.stdout)
            self.assertIn("health=Good->Good", res.stdout)

    def test_dead_health_returns_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bq, usb = self._write_tree(
                Path(tmp),
                {"health": "Dead", "capacity_level": "Critical", "capacity": "0", "charge_now": "0"},
            )
            res = self._run(bq, usb, "--samples", "1", "--interval", "0", "--max-vdiff-mv", "10000")
            self.assertEqual(res.returncode, 1)
            self.assertIn("health=Dead", res.stderr)


if __name__ == "__main__":
    unittest.main()
