from itertools import product

from run_native_renderer import variants


def test_switches_are_independent_of_parent_environment(monkeypatch):
    keys = ["RAYLINK_DX12_" + name for name in ("SHARED_TABLES", "DIRECT_CBV", "SHADER_TIMINGS")]
    for key in keys:
        monkeypatch.setenv(key, "unexpected")

    def cases(name):
        return sorted(tuple(env[key] for key in keys) for env in variants(name))

    bits = ("0", "1")
    assert cases("scene") == list(product(bits, bits, bits))
    assert cases("rollover") == list(product(bits, bits, ("0",)))
    assert cases("pipelines") == list(product(("0",), ("0",), bits))
    assert cases("views") == [("0", "0", "0")]
