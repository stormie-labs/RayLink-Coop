"""The single-frustum fast path must preserve all owner-side visits and their order."""
import argparse
import os
import subprocess

from native_slice import scratch
from visibility_probe import compile_probe


def test_single_frustum_preserves_owner_visits():
    with scratch("static-visibility") as work:
        exe = compile_probe(work)
        for workers, verify in [("", ""), ("4", ""), ("10", ""), ("1", ""), ("2", ""), ("3", ""), ("2", "1")]:
            env = dict(os.environ, RAYLINK_DX12_STATIC_WORKERS=workers, RAYLINK_DX12_STATIC_VERIFY=verify)
            active = workers in ("1", "2", "3")
            mode = "verify" if verify else "apply" if active else "off"
            subprocess.run([exe, mode], check=True, cwd=work, env=env, timeout=30)


def benchmark():
    with scratch("static-benchmark") as work:
        exe = compile_probe(work)
        baseline = None
        for workers in ("0", "1", "2", "3"):
            env = dict(os.environ, RAYLINK_DX12_STATIC_WORKERS=workers, RAYLINK_DX12_STATIC_VERIFY="")
            run = subprocess.run([exe, "bench"], cwd=work, env=env, check=True, timeout=60,
                                 creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS, capture_output=True, text=True)
            print(f"workers={workers}\n{run.stdout}", end="")
            sums = [line.split("checksum=")[1] for line in run.stdout.splitlines() if "checksum=" in line]
            if baseline is None:
                baseline = sums
            assert sums and sums == baseline


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", action="store_true", help="Time the synthetic CPU traversal on this machine.")
    if parser.parse_args().benchmark:
        benchmark()
    else:
        test_single_frustum_preserves_owner_visits()
