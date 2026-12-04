"""A test on the shared helpers; a docstring may say def definition( and vcvars64 freely."""
from static_support import make
import static_support

# vcvars64 is found by native_slice; local function check( lives in tests/lua/support
TEXT = "local function check(cond)"
NAME = "from test_x import y"


def test_make():
    assert make and static_support
