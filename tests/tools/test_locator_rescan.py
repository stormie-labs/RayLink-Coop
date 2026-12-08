"""The filesystem index takes its recursive guard before the index lock."""

import re

import pytest

from conftest import ROOT


@pytest.mark.parametrize("entry", ["rescan_pathes", "rescan_path", "append_path", "load_all_unloaded_archives"])
def test_scan_entry_preserves_lock_order(entry):
    source = (ROOT / "engine/src/xrCore/LocatorAPI.cpp").read_text(encoding="utf-8", errors="replace")
    body = re.search(rf"CLocatorAPI::{entry}\([^\n]*\)\s*\{{(.*?)^\}}", source, re.S | re.M).group(1)
    outer = body.find("FS_FILES_GUARD;")
    index_lock = body.find("xrSRWLockGuard guard(m_files_lock);")
    if entry == "rescan_pathes":
        assert index_lock == -1
        assert 0 <= outer < body.index("rescan_path(")
    else:
        assert 0 <= outer < index_lock
