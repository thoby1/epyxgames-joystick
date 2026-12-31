"""Exercise the swimming race loop after the ready prompt and starter delay."""

from pathlib import Path
import vice as t
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
import argparse, json

p = argparse.ArgumentParser()
for name in ("rom", "report", "vice"):
    p.add_argument("--" + name, type=Path, required=True)
a = p.parse_args()
a.report.mkdir()
rom = a.rom.read_bytes()
meta = t.manifest()
assert t.sha(rom) == meta["sha256"]
H = meta["hold_labels"]


def test(job):
    i, reg, mode = job
    d = a.report / f"{reg}-{i}-{mode}"
    d.mkdir()
    row = dict(id=i, region=reg, mode=mode, status="FAIL")
    g = t.GAMES["SG1"]
    opt = SimpleNamespace(
        vice=str(a.vice.resolve()),
        timeout=50,
        video_driver="dummy",
        display=False,
        joy_driver="joystick",
        region=reg,
    )
    m = None
    try:
        with t.session(rom, opt, d) as (m, *_):
            t.cassette(m, g)
            t.boot_game(m, "SG1", g)
            t.dispatch_event(m, "SG1", g, t.CASES[i - 1], mode)
            assert m.bounded([0xE214], 60, pattern=(0, 16, 0)) == 0xE214
            m.clear()
            m.advance(60000)
            m.joy(t.FIRE)
            for _ in range(5):
                m.advance(60000)
            m.clear()
            assert m.bounded([0xE330], 160, pattern=(0,)) == 0xE330
            assert m.read(0xE330, 0xE332) == bytes.fromhex("4c60df")
            m.screenshot(d / "race.png")
            for port in (1, 2):
                m.joy(16, port)
                for _ in range(5):
                    m.advance(60000)
                m.clear()
                m.advance(24000)
            assert m.bounded([0xE330], 60, pattern=(0,)) == 0xE330
            for attempt in range(2):
                m.joy(16, 1)
                m.joy(16, 2)
                assert m.bounded([H["start_hold"]], 30, (16,), clear_after=False) == H["start_hold"]
                if attempt == 0:
                    m.goto(H["tick"])
                    m.goto(H["tick"], repeat=True)
                    m.screenshot(d / "panel.png")
                    m.clear()
                    m.goto(H["cancel"])
                    assert m.bounded([0xE330], 40) == 0xE330
                    m.advance(50000)
                    m.screenshot(d / "resumed.png")
                    row["cancel"] = "PASS"
                else:
                    m.goto(H["accepted"])
                    m.goto(H["release_wait"])
                    m.clear()
                    m.goto(g["loop"])
                    assert b"COMPETE IN ALL THE EVENTS" in m.read(0x400, 0x7E7)
                    row["exit"] = "PASS"
            row["status"] = "PASS"
    except Exception as ex:
        row.update(error=repr(ex), pc=hex(m.last_pc or 0) if m else None)
    print(row, flush=True)
    return row


with ThreadPoolExecutor(4) as pool:
    rows = list(
        pool.map(
            test,
            [
                (i, r, mode)
                for r in ("pal", "ntsc")
                for i in (6, 7)
                for mode in ("practice", "competition")
            ],
        )
    )
(a.report / "results.json").write_text(
    json.dumps(dict(crt_sha256=t.sha(rom), results=rows), indent=2)
)
assert all(x["status"] == "PASS" for x in rows)
