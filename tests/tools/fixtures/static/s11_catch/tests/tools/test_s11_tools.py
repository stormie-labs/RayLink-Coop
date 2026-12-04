"""A test of the fixture that loads a tool module by its name."""
import importlib


def test_loaded():
    assert importlib.import_module("s11_loaded").VALUE == 2
