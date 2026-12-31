"""Exit during a moving Log Rolling match with both orders of Fire input."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import vice as t
from rendered_panel import verify
from source import overlay


def test(case):
    reg, mode, joysticks, first = case
    result = dict(region=reg, mode=mode, joysticks=joysticks, first_port=first)
    d = args.report / f"{reg}-{mode}-{joysticks}-{first}"
    d.mkdir()
    g = t.GAMES["WOG"]
    h = meta["hold_labels"]
    event = next(e for e in t.CASES if e["id"] == 28)
    opt = SimpleNamespace(
        vice=str(args.vice.resolve()),
        timeout=45,
        video_driver="dummy",
        display=False,
        joy_driver="joystick",
        region=reg,
    )
    try:
        with t.session(rom, opt, d) as (m, *_):
            t.cassette(m, g)
            t.boot_game(m, "WOG", g)
            if m.byte(0x087D) != joysticks:
                t.choose(m, "WOG", g, 4)
                m.goto(g["loop"])
            assert m.byte(0x087D) == joysticks
            t.dispatch_event(m, "WOG", g, event, mode)
            assert m.read(0x1133, 0x1135) == bytes.fromhex("2040df")
            assert m.bounded(event["probes"], 60, pattern=(0, 16, 0, 4, 0, 8)) in event["probes"]
            for mask in [0, 16, 16, 0, 4, 8, 4, 8, 4, 8, 4, 8] * 2 + [0]:
                m.joy(mask)
                m.advance(35000)
            assert m.screenshot(d / "rolling.png")
            # Confirm that the native match loop advances before sending the chord.
            frame = m.byte(10)
            m.advance(35000)
            assert frame != m.byte(10)
            assert m.screenshot(d / "moving.png")
            assert (d / "moving.png").read_bytes() != (d / "rolling.png").read_bytes()
            for cancel in (True, False):
                m.joy(t.FIRE, first)
                for _ in range(4):
                    m.advance(6000)
                m.joy(t.FIRE, 3 - first)
                hit = m.bounded([h["start_hold"]], 8, pattern=(16,), clear_after=False)
                assert hit == h["start_hold"], "No hold detected"
                m.goto(h["frame"])
                for _ in range(8):
                    m.goto(h["tick"], repeat=True)
                assert m.screenshot(d / "hold.png")
                verify(d / "hold.png", overlay.art())
                if cancel:
                    m.clear()
                    m.goto(h["restore_cia"])
                    m.advance(42000)
                    assert m.screenshot(d / "resumed.png")
                    result["cancel"] = "PASS"
                else:
                    m.goto(h["accepted"])
                    m.goto(h["release_wait"])
                    m.goto(h["release_wait"], repeat=True)
                    m.goto(h["release_wait"], repeat=True)
                    assert m.screenshot(d / "release.png")
                    verify(d / "release.png", overlay.art(True), release=True)
                    m.clear()
                    m.goto(g["loop"])
                    assert m.byte(0x087D) == joysticks
                    assert m.screenshot(d / "menu.png")
                    result["exit"] = "PASS"
            result["status"] = "PASS"
    except Exception as ex:
        result.update(status="FAIL", error=repr(ex))
    print(result, flush=True)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("rom", "vice", "report"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--jobs", type=int, default=4)
    args = p.parse_args()
    args.report.mkdir()
    meta = t.manifest()
    rom = args.rom.read_bytes()
    assert t.sha(rom) == meta["sha256"]
    cases = [
        (r, m, n, f)
        for r in ("pal", "ntsc")
        for m in ("practice", "competition")
        for n in (1, 2)
        for f in (1, 2)
    ]
    with ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(test, cases))
    (args.report / "results.json").write_text(
        json.dumps(dict(crt_sha256=t.sha(rom), results=results), indent=2)
    )
    assert all(x["status"] == "PASS" for x in results)
