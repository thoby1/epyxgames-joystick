"""Re-enter Ski Jump with short Fire presses after returning to the Winter Games menu."""

from pathlib import Path
import vice as t
from types import SimpleNamespace
import argparse, json, hashlib

p = argparse.ArgumentParser()
p.add_argument("--rom", type=Path, required=True)
p.add_argument("--vice", required=True)
p.add_argument("--report", type=Path, required=True)
p.add_argument("--region", choices=["pal", "ntsc"], default="pal")
a = p.parse_args()
a.report.mkdir()
rom = a.rom.read_bytes()
meta = t.manifest()
assert meta["sha256"] == hashlib.sha256(rom).hexdigest()
key = "WG"
g = t.GAMES[key]
event = next(x for x in t.CASES if x["game"] == key and x["name"] == "Ski Jump")
opt = SimpleNamespace(
    vice=str(Path(a.vice).resolve()),
    timeout=40,
    video_driver="dummy",
    display=False,
    joy_driver="joystick",
    region=a.region,
)
row = {"region": a.region, "status": "FAIL", "game": key, "event": event["name"]}
try:
    with t.session(rom, opt, a.report) as (m, v, driver):
        t.cassette(m, g)
        t.boot_game(m, key, g)
        H = meta["hold_labels"]

        def tap(choice):
            m.clear()
            m.goto(g["loop"])
            for _ in range(12):
                current = m.byte(0x30)
                if current == choice:
                    break
                m.joy(t.DOWN)
                for __ in range(30):
                    m.goto(g["loop"], repeat=True)
                    if m.byte(0x30) != current:
                        break
                m.clear()
                for __ in range(3):
                    m.goto(g["loop"], repeat=True)
            t.check(m.byte(0x30) == choice, "Cursor did not move to selected row")
            m.joy(t.FIRE, 2)
            m.advance(25000)
            m.clear()
            m.goto(g["ret"])
            t.check(m.registers()["X"] == choice, "Incorrect confirmed row")

        tap(g["practice"])
        row["practice_select"] = "PASS"
        m.goto(g["loop"])
        tap(event["index"] - g["first"])
        row["ski_jump_select"] = "PASS"
        m.goto(0x0903)
        t.check(m.registers()["X"] == event["index"], "Wrong event loader")
        m.goto(event["entry"])
        hit = m.bounded(event["probes"], 100, pattern=(0, t.FIRE, 0, t.LEFT))
        t.check(hit in event["probes"], "Sport input was not reached")

        def quit_to(target):
            m.joy(t.FIRE, 1)
            m.joy(t.FIRE, 2)
            m.goto(H["start_hold"])
            m.goto(H["accepted"])
            m.clear()
            m.goto(target)

        quit_to(g["loop"])
        row["quit_to_winter_menu"] = "PASS"
        tap(g["practice"])
        row["practice_select_after_quit"] = "PASS"
        m.goto(g["loop"])
        quit_to(t.POLL)
        t.calibrate(m)
        row["collection_quit_from_event_selection"] = "PASS"
        row["status"] = "PASS"
except Exception as ex:
    row["error"] = str(ex)
(a.report / "result.json").write_text(
    json.dumps({"crt_sha256": meta["sha256"], "result": row}, indent=2) + "\n"
)
print(json.dumps(row), flush=True)
raise SystemExit(0 if row["status"] == "PASS" else 1)
