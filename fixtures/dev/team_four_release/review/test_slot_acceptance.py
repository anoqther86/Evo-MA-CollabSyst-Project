from pathlib import Path
import subprocess
import sys
import unittest

import slot_label


class DeskAcceptance(unittest.TestCase):
    def test_handoff_to_hold(self):
        self.assertEqual(slot_label.slot_label(30), "HOLD")

    def test_end_of_hold(self):
        self.assertEqual(slot_label.slot_label(59), "HOLD")

    def test_demonstration(self):
        command = [sys.executable, str(Path(slot_label.__file__))]
        result = subprocess.run(command, capture_output=True, text=True, timeout=3)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.splitlines(), ["HOLD"])
