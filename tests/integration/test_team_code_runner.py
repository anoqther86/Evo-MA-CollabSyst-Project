import base64
import io
import json
import os
import subprocess
import sys

import pytest


@pytest.mark.parametrize("args", ["peek", [1], ["a" * 1025], ["a"] * 33, ["\x00"]])
def test_entry_arguments_reject_invalid_values(args):
    with pytest.raises(ValueError):
        code_runner.entry_arguments(args)


def test_entry_arguments_reach_the_pinned_program_verbatim(tmp_path):
    entry = tmp_path / "read_args.py"
    entry.write_text("import json,sys\nprint(json.dumps(sys.argv[1:]))")
    expected = ["show", "Hall A", "--at", "10:15", ";literal", ""]
    result = subprocess.run([sys.executable, "-I", "-B", "-c", code_runner.DRIVER, "code.run",
                             str(entry), *expected], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == expected

from evo_ma.integration import code_runner


def test_snapshot_preserves_the_bytes_and_rejects_ambiguous_paths():
    data = b"message = 'hello'\r\n"
    encoded = base64.b64encode(data).decode()
    assert code_runner._sources({"package/main.py": encoded}) == {"package/main.py": data}
    for name in ("", "../sample.py", "/sample.py", "./sample.py", "sample//main.py", "C:\\sample.py"):
        with pytest.raises(ValueError):
            code_runner._sources({name: encoded})
    with pytest.raises(ValueError):
        code_runner._sources({"sample.py": "%%%bad encoding"})


def test_unittest_suite_is_frozen_independently_from_submitted_files(tmp_path):
    trusted = tmp_path / "test_public.py"
    trusted.write_bytes(b"# original suite")
    (tmp_path / "README.md").write_bytes(b"not executable")
    loaded = code_runner._read_suite(tmp_path)
    trusted.write_bytes(b"# future suite")
    assert loaded == {"test_public.py": b"# original suite"}
    trusted.unlink()
    with pytest.raises(ValueError):
        code_runner._read_suite(tmp_path)


def test_wire_requires_a_complete_bounded_message(monkeypatch):
    payload = {"action": "hello"}
    stream = io.BytesIO()
    code_runner._send(stream, payload)
    stream.seek(0)
    assert code_runner._read(stream) == payload
    monkeypatch.setattr(code_runner, "MAX_MESSAGE", 6)
    for invalid in (b"{}", b"012345678\n", b"[]\n"):
        with pytest.raises(ValueError):
            code_runner._read(io.BytesIO(invalid))


@pytest.mark.skipif(os.name != "posix", reason="The driver runs inside Linux")
def test_unittest_driver_separates_real_assertion_from_errors_skips_and_printed_text(tmp_path):
    suite = tmp_path / "public"
    suite.mkdir()
    source = """import unittest
class Counter(unittest.TestCase):
    def test_difference(self):
        self.assertEqual(1, 2)
    def test_error(self):
        raise ValueError('invalid counter')
    def test_skip(self):
        self.skipTest('unavailable')
    def test_text(self):
        print('RUNNER_RESULT failure string printed by ordinary application')
"""
    (suite / "test_counter.py").write_text(source)
    result = subprocess.run([sys.executable, "-I", "-B", "-c", code_runner.DRIVER, "code.test",
                             "test-marker ", str(suite)], capture_output=True, text=True, timeout=5)
    assert result.returncode == 1
    record = json.loads(result.stdout.rstrip().splitlines()[-1].removeprefix("test-marker "))
    assert record == {"tests_run": 4, "passed": False, "assertion_failures": [
        {"test": "public/test_counter.py::Counter.test_difference", "assertion": "1 != 2",
         "check": "self.assertEqual(1, 2)"}]}
