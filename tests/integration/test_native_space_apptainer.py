"""Optional deployment test. Run with the verified native launcher and installed Python image."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import pytest

from evo_ma.integration.native_space import NativeSpace


@pytest.mark.skipif(not all(os.environ.get(n) for n in ("EVO_NATIVE_TEST_LAUNCHER","EVO_NATIVE_TEST_IMAGE")),
                    reason="Requires the verified native Apptainer launcher and Python SIF.")
def test_unfamiliar_actor_tests_another_actors_exact_code_in_two_isolations():
    from evo_ma.integration.code_runner import VerifiedCodeRunner

    launcher = Path(os.environ["EVO_NATIVE_TEST_LAUNCHER"])
    image = os.environ["EVO_NATIVE_TEST_IMAGE"]
    with TemporaryDirectory(prefix="evo-native-test-",dir="/tmp") as temp:
        base = Path(temp)
        suite = base/"suite"
        suite.mkdir()
        (suite/"test_sizes.py").write_text("import unittest\nfrom sizes import area\n"
            "class Check(unittest.TestCase):\n    def test_area(self):\n        self.assertEqual(area(2, 5), 10)\n")
        socket = base/"verified.sock"
        proc = subprocess.Popen([sys.executable,"-m","evo_ma.integration.code_runner","serve","--socket",str(socket),
                                 "--image",image,"--public-tests",str(suite),"--review-tests",str(suite)])
        try:
            for _ in range(300):
                if socket.is_socket() or proc.poll() is not None:
                    break
                time.sleep(.2)
            runner = VerifiedCodeRunner.connect(socket)
            space = NativeSpace(base/"data","botanical",["forester","broker","botanist","cartographer"],
                                launcher=launcher, code_runner=runner)
            grants = ["files.write","artifacts.export"]
            old = space.publish("forester","sizes.py","def area(w,h): return w+h\n",grants=grants)
            fixed = space.publish("forester","sizes.py","def area(w,h): return w*h\n",grants=grants)
            with pytest.raises(ValueError):
                space.execute("cartographer","files.read",{"path":"sizes.py"},grants=["files.read"])
            for ref, passed in [(old,False), (fixed,True)]:
                received, = space.open_files("cartographer",[ref],grants=["files.read"])
                assert received["sha256"] == ref["sha256"]
                result = space.execute("cartographer","code.test",{},grants=["code.test"],inputs=[ref])
                assert result["ok"] and result["passed"] is passed, result
                assert result["tests_run"] == 1 and result["snapshot_hashes"] == {"sizes.py":ref["sha256"]}
                assert result["verification_id"] == runner.verification_id
        finally:
            proc.terminate()
            proc.wait(timeout=10)
