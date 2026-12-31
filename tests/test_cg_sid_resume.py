"""Measure native SID register-write activity before and after cancelling quit.

Only counts are retained; no audio recordings or SID register sequences.
"""

from pathlib import Path
import vice as t
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
import argparse, json, struct, hashlib

p = argparse.ArgumentParser()
p.add_argument("--rom", type=Path, required=True)
p.add_argument("--report", type=Path, required=True)
p.add_argument("--vice", default="/usr/bin/x64sc")
p.add_argument("--jobs", type=int, default=4)
p.add_argument("--display", action="store_true")
p.add_argument("--joy-driver", choices=("auto", "joystick", "binary", "text"), default="joystick")
p.add_argument("--video-driver", default="system")
p.add_argument("--region", choices=("pal", "ntsc"), default="pal")
a = p.parse_args()
a.report.mkdir()
rom = a.rom.read_bytes()
meta = t.manifest()
assert hashlib.sha256(rom).hexdigest() == meta["sha256"]


def test(e):
    g = t.GAMES["CG"]
    d = a.report / str(e["id"])
    d.mkdir()
    row = {"id": e["id"], "event": e["name"], "status": "FAIL"}
    opt = SimpleNamespace(
        vice=a.vice,
        timeout=30,
        video_driver=a.video_driver,
        display=a.display,
        joy_driver=a.joy_driver,
        region=a.region,
    )
    try:
        with t.session(rom, opt, d) as (m, v, driver):

            def count_writes():
                b = m.request(
                    0x12, struct.pack("<HHBBBBB", 0xD400, 0xD418, 0, 1, 2, 0, 0), response=0x11
                )
                num = int.from_bytes(b[:4], "little")
                try:
                    # Equal native execution budget on both sides of the pause.
                    m.advance(60000)
                    b = m.request(0x11, struct.pack("<I", num), response=0x11)
                    return int.from_bytes(b[13:17], "little")
                finally:
                    m.remove(num)

            def hold_cancel(H):
                m.joy(t.FIRE, 1)
                m.joy(t.FIRE, 2)
                m.goto(H["start_hold"])
                m.goto(H["frame"])
                m.bounded([H["accepted"]], 3, pattern=(t.FIRE,), count=60000, clear_after=False)
                m.clear()
                m.goto(H["restore"])

            def native():
                h = m.bounded(e["probes"], 32, pattern=(0, t.FIRE, 0, t.LEFT, 0, t.RIGHT))
                if h not in e["probes"]:
                    raise AssertionError("Game poll not reached")

            t.cassette(m, g)
            t.boot_game(m, "CG", g)
            m.goto(g["loop"])
            row["menu_writes_before"] = count_writes()
            m.goto(g["loop"])
            hold_cancel(meta["cg_labels"]["0"])
            m.goto(g["loop"])
            row["menu_writes_after"] = count_writes()
            m.goto(g["loop"])
            if row["menu_writes_before"] > 0 and row["menu_writes_after"] == 0:
                raise AssertionError("Menu SID register activity did not resume")
            t.dispatch_event(m, "CG", g, e, "practice")
            native()
            banks = {
                b[3 : 3 + b[2]].decode("ascii", "replace").lower(): int.from_bytes(b[:2], "little")
                for b in m.table(m.request(0x82))
                if len(b) >= 3
            }

            def visible():
                return bool(
                    m.request(0x01, struct.pack("<BHHBH", 0, 0xD011, 0xD011, 0, banks["io"]))[2]
                    & 16
                )

            for i in range(30):
                m.advance(35000)
                native()
                if visible() and i >= 2:
                    break
            row["sport_writes_before"] = count_writes()
            native()
            hold_cancel(meta["cg_labels"]["1"])
            native()
            row["sport_writes_after"] = count_writes()
            # Some screens are silent; advancing-game SID counts are observations,
            # not a requirement for an idle native sport to synthesize sound.
            row["sport_audio_activity_observed_after"] = row["sport_writes_after"] > 0
            row["status"] = "PASS"
    except Exception as ex:
        row["error"] = str(ex)
    print(json.dumps(row), flush=True)
    return row


with ThreadPoolExecutor(max_workers=a.jobs) as pool:
    r = list(pool.map(test, [e for e in t.CASES if e["game"] == "CG"]))
(a.report / "results.json").write_text(
    json.dumps({"crt_sha256": meta["sha256"], "region": a.region, "results": r}, indent=2) + "\n"
)
print("PASS", sum(x["status"] == "PASS" for x in r), "/", len(r), flush=True)
raise SystemExit(0 if all(x["status"] == "PASS" for x in r) else 1)
