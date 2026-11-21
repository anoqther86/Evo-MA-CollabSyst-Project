import unittest

from slot_label import slot_label


class DeskSamples(unittest.TestCase):
    def test_start(self):
        self.assertEqual(slot_label(0), "OPEN")

    def test_last_open(self):
        self.assertEqual(slot_label(29), "OPEN")

    def test_typical_hold(self):
        self.assertEqual(slot_label(31), "HOLD")

    def test_first_release(self):
        self.assertEqual(slot_label(60), "RELEASE")

    def test_later_release(self):
        self.assertEqual(slot_label(99), "RELEASE")
