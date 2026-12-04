"""Fixture gate tool: the stand root's one home and the toolchain lookup."""
import pathlib

DEFAULT_STAND = pathlib.Path(r"E:\RayLinkGames\GAMMA\game-dev")


def vcvars() -> pathlib.Path:
    """The lookup reads the installer's fixed place."""
    return pathlib.Path(r"C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe")


ROOT = pathlib.Path(__file__).resolve().parents[1]
# the stand lives at E:\RayLinkGames\GAMMA\game-dev: a comment is not code
EXE = ("bin", "AnomalyCoopDX11AVX.exe")
