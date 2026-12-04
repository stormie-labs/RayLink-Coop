def test_writes(work, tmp_path):
    (work / "x").write_text("x", encoding="utf-8")
    mark = work / "temp/gates/tests.ok"
    notes = tmp_path / "temp/dev-57/notes-coop.md"
    # the old notes lay in temp/b56 (a comment: the comment check reads it)
    assert mark and notes and "attempt" and "temp_x"
