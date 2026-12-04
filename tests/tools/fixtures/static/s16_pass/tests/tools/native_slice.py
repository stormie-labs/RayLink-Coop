def definition(where, signature):
    """The one cutter of a C++ function."""
    return f"{where}{signature}"


def msvc_env() -> str:
    return "vcvars64.bat"
