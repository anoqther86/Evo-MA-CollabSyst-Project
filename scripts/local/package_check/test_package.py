"""General smoke check for the manual runner. Behavioral checks belong to the work order."""
from pathlib import Path
import unittest


class PackageCheck(unittest.TestCase):
    def test_package_and_python_syntax(self):
        files = [file for file in Path("/candidate").rglob("*") if file.is_file()]
        self.assertTrue(any(file.stat().st_size for file in files))
        for file in files:
            if file.suffix == ".py":
                compile(file.read_bytes(), str(file), "exec")
