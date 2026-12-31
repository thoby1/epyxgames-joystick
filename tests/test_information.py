"""Use native menu selections and joystick input to test information screens."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import argparse
import json
import traceback
import vice as t

# Zero-based item, native wait and first release-wait caller after returning.
SCREENS = [
    ("SG1", 4, "records", 0x0EC4, 0x16F4),
    ("SG1", 5, "opening", 0x7FE0, 0x16F4),
    ("SG2", 6, "records", 0x1272, 0x1B00),
    ("SG2", 7, "opening", 0x7624, 0x1B00),
    ("SG2", 8, "closing", 0x1056, 0x1B00),
    ("WG", 5, "records", 0x1246, 0x1ADF),
    ("WG", 6, "opening", 0x85DF, 0x1ADF),
    ("WOG", 5, "records", 0x1340, 0x1B70),
    ("CG", 4, "scores", 0x1F7E, 0x1F02),
    ("CG", 5, "title", 0x0D70, 0x1F02),
]


def run(job):
    (key, index, name, poll, gate), region = job
    row = dict(game=key, screen=name, region=region, status="FAIL")
    g = t.GAMES[key]
    d = args.report / f"{key}-{name}-{region}"
    d.mkdir()
    h = meta["cg_labels"]["0"] if key == "CG" else meta["hold_labels"]
    opt = SimpleNamespace(
        vice=str(args.vice.resolve()),
        timeout=45,
        video_driver="dummy",
        display=False,
        joy_driver="joystick",
        region=region,
    )
    try:
        with t.session(rom, opt, d) as (m, *_):
            t.cassette(m, g)
            t.boot_game(m, key, g)
            native = m.read(g["loop"], g["loop"] + 15)

            def expect(pc, *bad):
                hit = m.goto(pc, *bad)
                t.check(hit == pc, f"Expected ${pc:04x}, got ${hit:04x}")

            def menu():
                expect(g["loop"], h["start_hold"], t.POLL)
                t.check(m.read(g["loop"], g["loop"] + 15) == native, "Wrong menu")
                m.advance(60000)
                expect(g["loop"], h["start_hold"], g["ret"], t.POLL)

            for trial in ("single", "both"):
                row["stage"] = trial + "-select"
                t.choose(m, key, g, index)
                expect(poll)
                if name in ("opening", "closing", "title"):
                    for _ in range(4):
                        m.advance(50000)
                    m.goto(poll)
                elif name == "scores":
                    m.advance(45000)
                else:
                    m.goto(poll, repeat=True)
                m.screenshot(d / (trial + ".png"))
                row["stage"] = trial + "-return"
                if trial == "single":
                    m.joy(t.FIRE)
                    m.advance(18000)
                    m.clear()
                    menu()
                else:
                    m.joy(t.FIRE, 1)
                    m.joy(t.FIRE, 2)
                    expect(gate, h["start_hold"], t.POLL)
                    row["stage"] = "held"
                    for port in (0, 2, 1):
                        if port:
                            m.joy(t.FIRE, 3 - port)
                            m.joy(0, port)
                        hit = m.bounded(
                            [h["start_hold"], t.POLL, g["loop"]],
                            22 if not port else 3,
                            pattern=(0 if port else 16,),
                            port=port or 2,
                            clear_after=False,
                        )
                        t.check(hit is None, f"Unexpected transition with held Fire: {hit}")
                    m.clear()
                    menu()
                row[trial] = "PASS"
            row["stage"] = "fresh-exit"
            m.joy(t.FIRE, 1)
            m.joy(t.FIRE, 2)
            expect(h["start_hold"], g["ret"])
            expect(h["accepted"], h["cancel"])
            m.clear()
            expect(t.POLL)
            row.update(status="PASS", fresh_exit="PASS")
            del row["stage"]
    except Exception as ex:
        row["error"] = str(ex)
        (d / "error.txt").write_text(traceback.format_exc())
    print(json.dumps(row), flush=True)
    return row


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for option in ("vice", "rom", "report"):
        p.add_argument("--" + option, type=Path, required=True)
    p.add_argument("--jobs", type=int, default=3)
    p.add_argument("--regions", nargs="+", default=["pal", "ntsc"])
    p.add_argument("--screens", nargs="+")
    args = p.parse_args()
    args.report.mkdir()
    rom = args.rom.read_bytes()
    meta = t.manifest()
    t.check(t.sha(rom) == meta["sha256"], "Wrong image")
    jobs = [
        (s, r)
        for r in args.regions
        for s in SCREENS
        if not args.screens or s[0] + "-" + s[2] in args.screens
    ]
    with ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(run, jobs))
    (args.report / "results.json").write_text(
        json.dumps(dict(crt_sha256=t.sha(rom), results=results), indent=2)
    )
    t.check(results and all(x["status"] == "PASS" for x in results), "Information screen failure")
