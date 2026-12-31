"""Compare native frames with the Exit display and the recovered screen."""

import argparse
import hashlib
import json
import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

import vice as t
from rendered_panel import verify
from source import overlay


def png_rows(path):
    with Image.open(path) as image:
        assert image.mode == "P"
        return np.array(image)


def difference(a, b, panel=None):
    assert a.shape == b.shape
    mask = a != b
    if panel:
        y, x = panel["y"], panel["x"]
        mask[y : y + 42, x : x + 96] = False
    rows = mask.sum(axis=1)
    return {
        "pixels": int(rows.sum()),
        "rows_over_160": int((rows > 160).sum()),
        "worst_row": int(rows.max()),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--rom", type=Path, required=True)
    p.add_argument("--report", type=Path, required=True)
    p.add_argument("--events", nargs="+", type=int)
    p.add_argument("--vice", required=True)
    p.add_argument("--region", choices=("pal", "ntsc"), default="pal")
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--active", action="store_true")
    p.add_argument("--hold", action="store_true", help="Check four points during a long hold")
    a = p.parse_args()
    a.report.mkdir()
    meta = t.manifest()
    rom = a.rom.read_bytes()
    assert hashlib.sha256(rom).hexdigest() == meta["sha256"]

    def test(e):
        d = a.report / str(e["id"])
        d.mkdir()
        k = e["game"]
        g = t.GAMES[k]
        H = meta["hold_labels"] if k != "CG" else meta["cg_labels"]["1"]
        opt = SimpleNamespace(
            vice=str(Path(a.vice).resolve()),
            timeout=40,
            video_driver="dummy",
            display=False,
            joy_driver="joystick",
            region=a.region,
        )
        row = {"event": e["name"], "id": e["id"]}
        try:
            with t.session(rom, opt, d) as (m, v, driver):
                banks = {
                    b[3 : 3 + b[2]].decode("ascii", "replace").lower(): int.from_bytes(
                        b[:2], "little"
                    )
                    for b in m.table(m.request(0x82))
                    if len(b) >= 3
                }

                def ib(addr):
                    return m.request(0x01, struct.pack("<BHHBH", 0, addr, addr, 0, banks["io"]))[2]

                t.cassette(m, g)
                t.boot_game(m, k, g)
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
                hit = m.bounded(probes, 32, pattern=(0, t.FIRE, 0, t.LEFT, 0, t.RIGHT))
                assert hit in probes, "No native poll"
                if a.active:
                    for mask in (t.FIRE, 0, t.RIGHT, 0, t.FIRE, 0, t.LEFT, 0):
                        m.joy(mask)
                        m.advance(35000)
                    m.clear()
                # Stabilize the native visible screen, including real native IRQs.
                for _ in range(25):
                    m.advance(35000)
                    hit = m.bounded(probes, 20, pattern=(0,))
                    assert hit in probes
                    if ib(0xD011) & 16:
                        break
                assert ib(0xD011) & 16
                for j in range(3):
                    m.advance(35000)
                    assert m.screenshot(d / f"native{j}.png")
                hit = m.bounded(probes, 32, pattern=(0,))
                assert hit in probes
                m.clear()
                assert m.screenshot(d / "native_poll.png")
                m.joy(t.FIRE, 1)
                m.joy(t.FIRE, 2)
                m.goto(H["start_hold"])
                m.goto(H["frame"])
                ticks = (4, 40, 80, 125) if a.hold else (4,)
                row["samples"] = []
                base = png_rows(d / "native_poll.png")
                native = [png_rows(d / f"native{j}.png") for j in range(3)]

                def compare(frame, panel=None):
                    # Allow normal movement in the three native reference frames.
                    variation = max(difference(base, ref, panel)["rows_over_160"] for ref in native)
                    change = difference(base, png_rows(frame), panel)
                    extra = max(0, change["rows_over_160"] - variation)
                    return dict(**change, variation=variation, extra_wide_lines=extra)

                for tick in range(1, ticks[-1] + 1):
                    m.goto(H["tick"], repeat=True)
                    if tick in ticks:
                        path = d / f"hold-{tick}.png"
                        assert m.screenshot(path)
                        panel = verify(path, overlay.art())
                        sample = dict(tick=tick, panel=panel, **compare(path, panel))
                        row["samples"].append(sample)
                        assert panel == row["samples"][0]["panel"], "Exit panel moved"
                        assert sample["extra_wide_lines"] <= 16, ("Background", tick, sample)
                m.clear()
                m.goto(H["cancel"])
                m.advance(35000)
                m.advance(35000)
                assert m.screenshot(d / "resumed.png")
                row["recovered"] = compare(d / "resumed.png")
                assert row["recovered"]["extra_wide_lines"] <= 16, ("Recovery", row["recovered"])
                row["status"] = "PASS"
        except Exception as ex:
            row.update(status="FAIL", error=str(ex))
        print(json.dumps(row), flush=True)
        return row

    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        rows = list(pool.map(test, [e for e in t.CASES if not a.events or e["id"] in a.events]))
    (a.report / "results.json").write_text(
        json.dumps(
            {"crt_sha256": meta["sha256"], "region": a.region, "active": a.active, "results": rows},
            indent=2,
        )
    )
    assert rows and all(r["status"] == "PASS" for r in rows)


if __name__ == "__main__":
    main()
