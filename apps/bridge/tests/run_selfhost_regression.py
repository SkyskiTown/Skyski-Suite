"""Normal functional regression; exclude dedicated adversarial/load suites."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def flatten(suite):
    for test in suite:
        if isinstance(test,unittest.TestSuite):
            yield from flatten(test)
        else:
            yield test

if __name__=="__main__":
    tests = unittest.defaultTestLoader.discover(str(ROOT/"tests"))
    selected = unittest.TestSuite(t for t in flatten(tests)
        if t.id().split(".")[0] not in {"test_adversarial_security","test_local_http"})
    result = unittest.TextTestRunner(verbosity=2).run(selected)
    sys.exit(not result.wasSuccessful())
