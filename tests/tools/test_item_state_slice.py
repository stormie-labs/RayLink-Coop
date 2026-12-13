from pathlib import Path

from item_state_slice import generate
from native_slice import ROOT, definition, scratch


def test_receive_handlers_can_move_independently():
    root = ROOT / "engine/src/xrGame/coop"
    with scratch("item_state") as work:
        source = work / "sources"
        source.mkdir()
        moved = []
        for path in root.rglob("*"):
            if path.suffix not in (".cpp", ".h"):
                continue
            text = path.read_text(encoding="utf-8-sig")
            for signature in ("bool host_on_state(PeerId from, Reader& r)\n",
                              "void on_item_state(PeerId from, Reader& r)\n"):
                if signature in text and "namespace items\n{" in text:
                    body = definition(text, signature)
                    moved.append(body)
                    text = text.replace(body, "")
            copy = source / path.relative_to(root)
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_text(text, encoding="utf-8")
        assert len(moved) == 2
        for index, body in enumerate(moved):
            (source / f"part{index}.cpp").write_text("namespace items\n{\n" + body + "\n}", encoding="utf-8")
        generate(source, work)
        generated = (work / "item_receive.inc").read_text(encoding="utf-8")
        assert all(body in generated for body in moved)
