"""Fixture gate tool: a second stand root and a system path outside the lookup."""
import pathlib

DEFAULT_STAND = pathlib.Path(r"E:\RayLinkGames\GAMMA\game-dev")
DEFAULT_STAND = pathlib.Path(r"E:\RayLinkGames\GAMMA\game-dev2")


def vcvars() -> pathlib.Path:
    return pathlib.Path(r"C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe")


TOOLS = pathlib.Path(r"C:\Program Files (x86)\Microsoft Visual Studio\Installer")
