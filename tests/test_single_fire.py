"""Compare single-button rendering with a local original CRT in VICE.
No memory writes. Analyze fixed pixels and report wide changes for review.
This is a sampling test. Moving images can legitimately differ.
"""

import os
import argparse
import numpy as np
from PIL import Image
from pathlib import Path
import vice as t
from patch import read_source as original
import json
import struct
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor


def boot(m, k, p):
    g = t.GAMES[k]
    if p:
        t.cassette(m, g)
        t.boot_game(m, k, g)
        return

    def key(row, col, val):
        m.request(0x74, struct.pack("<BBBH", row, col, val, 0))

    def press(keys, target):
        for r, c in keys:
            key(r, c, 1)
        m.goto(target)
        for r, c in keys:
            key(r, c, 0)

    m.goto(t.POLL)
    f = g["f"]
    press(([(1, 7)] if f % 2 else []) + [(0, [4, 5, 6][f // 2])], 0x4100)
    assert m.byte(0xFC) == f
    m.goto(0xC637)
    press([(4, 7)], 0xC680)
    if k == "SG1":
        m.goto(0xC437)
        press([(1, 5)], 0xC10E)
        m.joy(t.FIRE)
        m.goto(0xC120)
        m.clear()
        m.goto(g["loop"])
    else:
        t.boot_game(m, k, g, patched=False)


def launch(m, e):
    k = e["game"]
    g = t.GAMES[k]
    t.dispatch_event(m, k, g, e, "practice")
    probes = e["probes"]
    if e["id"] == 14:
        m.goto(0x2E4E)
        m.joy(t.DOWN)
        m.goto(0x2E4E, repeat=True)
        m.clear()
        m.goto(0x2E4E, repeat=True)
        m.joy(t.FIRE)
        m.goto(0x2E71)
        m.clear()
        probes = [p for p in probes if p not in (0x2E4E, 0x2E71)]
    hit = m.bounded(probes, 50, pattern=(0, t.FIRE, 0, t.LEFT, 0, t.RIGHT))
    assert hit in probes
    return hit


def sample(e, region, patched, late, d, rom, opt):
    i = e["id"]
    d.mkdir(parents=True)
    with t.session(rom, opt, d, patched=patched) as (m, *_):
        boot(m, e["game"], patched)
        launch(m, e)
        m.clear()
        lead = (
            [0, 16, 16, 0, 4, 8, 4, 8, 4, 8, 4, 8] * 2 + [0]
            if i == 28
            else [0, 16, 0, 8, 0, 16, 0, 4, 0]
        )
        for mask in lead:
            m.joy(mask)
            m.advance(35000)
        if late:
            for n in range(45 if i in (3, 4, 6, 7, 10, 15, 17, 19, 20, 22, 23, 31) else 21):
                m.joy([0, 16, 0, 4, 8, 4, 8, 0, 1, 2][n % 10])
                m.advance(62000)
        for j, port in enumerate([0, 2, 0, 1, 0, 2, 0, 1, 0]):
            m.clear()
            if port:
                m.joy(t.FIRE, port)
            for n in range(5):
                m.advance(33500)
                assert m.screenshot(d / f"{j}{n}.png")
        (d / "done").touch()


def load(d):
    assert (d / "done").exists()
    a = np.stack([np.array(Image.open(f)) for f in sorted(d.glob("??.png"))])
    assert len(a) == 45
    return a


def measure(d, tag):
    x = load(d / "orig")
    a = load(d / tag)
    assert a.shape == x.shape
    stable = (x == x[0]).all(0)
    idx = np.repeat([0, 2, 0, 1, 0, 2, 0, 1, 0], 5)
    base = (a[idx == 0] == x[0]).all(0) & stable
    dif = (a != x[0]) & base
    raw = (a != x[0]) & stable
    r = {
        "static_pixels": int(stable.sum()),
        "common_pixels": int(base.sum()),
        "neutral_max_line": int(raw[idx == 0].sum(2).max()),
    }
    for port in (1, 2):
        z = dif[idx == port].sum(2)
        r[f"p{port}_max_line"] = int(z.max())
        r[f"p{port}_wide_samples"] = int((z.max(1) >= 80).sum())
        r[f"p{port}_raw_max_line"] = int(raw[idx == port].sum(2).max())
    return r


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("original", "rom", "vice", "report"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--events", type=int, nargs="+", choices=range(1, 38))
    p.add_argument("--region", choices=("pal", "ntsc", "both"), default="both")
    p.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
    p.add_argument("--video-driver", default="dummy")
    args = p.parse_args()
    args.report.mkdir()
    roms = [original(args.original), args.rom.read_bytes()]
    assert t.sha(roms[1]) == t.manifest()["sha256"]

    def test(job):
        e, reg, phase = job
        d = args.report / phase / reg / str(e["id"])
        opt = SimpleNamespace(
            vice=str(args.vice.resolve()),
            timeout=80,
            video_driver=args.video_driver,
            display=False,
            joy_driver="joystick",
            region=reg,
        )
        for k, name in enumerate(("orig", "patched")):
            sample(e, reg, k, phase == "late", d / name, roms[k], opt)
        row = dict(id=e["id"], event=e["name"], region=reg, phase=phase, **measure(d, "patched"))
        print(row, flush=True)
        return row

    jobs = [
        (e, r, phase)
        for phase in ("early", "late")
        for r in ("pal", "ntsc")
        for e in t.CASES
        if (not args.events or e["id"] in args.events) and args.region in (r, "both")
    ]
    with ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(test, jobs))
    (args.report / "results.json").write_text(
        json.dumps(dict(crt_sha256=t.sha(roms[1]), results=rows), indent=2)
    )
    if any(q["p1_wide_samples"] or q["p2_wide_samples"] for q in rows):
        raise SystemExit("Review the flagged single-Fire frames")
