"""Real raster-time root menu chord (no breakpoint controls press duration)."""

from pathlib import Path
import vice as t
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
import os
import argparse, json, struct

p = argparse.ArgumentParser()
p.add_argument("--rom", type=Path, required=True)
p.add_argument("--vice", required=True)
p.add_argument("--report", type=Path, required=True)
p.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
p.add_argument("--games", nargs="+", choices=list(t.GAMES), default=list(t.GAMES))
p.add_argument("--regions", nargs="+", choices=["pal", "ntsc"], default=["pal", "ntsc"])
p.add_argument("--staggers", nargs="+", type=int, default=[0, 85, 180])
p.add_argument("--joy-driver", choices=["joystick", "auto", "binary", "text"], default="joystick")
a = p.parse_args()
a.report.mkdir()
rom = a.rom.read_bytes()
meta = t.manifest()
t.check(t.sha(rom) == meta["sha256"], "Wrong CRT build")


def run(job):
    key, region, port, stagger = job
    g = t.GAMES[key]
    d = a.report / f"{key}-{region}-{port}-{stagger}"
    d.mkdir()
    row = dict(
        game=key, region=region, first_port=port, stagger_ms=stagger, status="FAIL", steps=[]
    )
    opt = SimpleNamespace(
        vice=str(Path(a.vice).resolve()),
        timeout=40,
        video_driver="dummy",
        display=False,
        joy_driver=a.joy_driver,
        region=region,
    )

    def check(cond, label):
        t.check(cond, label)
        row["steps"].append(label)

    try:
        with t.session(rom, opt, d) as (m, v, driver):
            row.update(vice=v, driver=driver)
            t.cassette(m, g)
            t.boot_game(m, key, g)
            m.clear()
            m.goto(g["loop"])
            lines, cpl, hz = (312, 63, 985248) if region == "pal" else (263, 65, 1022727)
            total = lines * cpl

            def cycles():
                r = m.registers()
                t.check(
                    0 <= r["LIN"] < lines and 0 <= r["CYC"] <= cpl, "Unexpected raster geometry"
                )
                return r["LIN"] * cpl + r["CYC"]

            def wait(ms):
                goal = round(ms * hz / 1000)
                elapsed = 0
                old = cycles()
                while elapsed < goal:
                    m.advance(max(1, min(1800, (goal - elapsed) // 2)))
                    new = cycles()
                    delta = (new - old) % total
                    t.check(delta > 0, "No emulated time elapsed")
                    elapsed += delta
                    old = new
                return round(elapsed * 1000 / hz, 3)

            def watch(addr):
                return int.from_bytes(
                    m.request(
                        0x12, struct.pack("<HHBBBBB", addr, addr, 0, 1, 4, 0, 0), response=0x11
                    )[:4],
                    "little",
                )

            def hits(n):
                return int.from_bytes(
                    m.request(0x11, struct.pack("<I", n), response=0x11)[13:17], "little"
                )

            H = meta["cg_labels"]["0"] if key == "CG" else meta["hold_labels"]
            probes = {
                k: watch(addr)
                for k, addr in [
                    ("confirm", g["ret"]),
                    ("hold", H["start_hold"]),
                    ("accept", H["accepted"]),
                    ("cancel", H["cancel"]),
                    ("collection", t.POLL),
                    ("restart", meta["hold_labels"]["restart"]),
                    ("game_menu", g["loop"]),
                    ("dispatch", 0x4100),
                ]
            }
            pos = 0x27 if key == "CG" else 0x30
            before = m.byte(pos)
            # Let the timing phase vary with the test, without aligning to input reads.
            wait(73 + stagger // 5 + port * 7)

            def start():
                m.joy(t.FIRE, port)
                if stagger:
                    wait(stagger)
                m.joy(t.FIRE, 3 - port)

            try:
                start()
                row["short_hold_ms"] = wait(2700)
                check(hits(probes["hold"]) > 0, "Short chord recognized")
                check(hits(probes["accept"]) == 0, "2.7-second chord must not qualify")
                check(hits(probes["confirm"]) == 0, "Short chord did not advance the native menu")
                m.joy(0, 3 - port)
                wait(120)
                check(hits(probes["confirm"]) == 0, "Release of one button did not advance")
                m.clear()
                wait(350)
                check(
                    hits(probes["cancel"]) == 1
                    and hits(probes["confirm"]) == 0
                    and m.byte(pos) == before,
                    "Cancelled chord preserves selected row",
                )
                check(hits(probes["collection"]) == 0, "Cancelled chord does not return")
                start()
                row["long_hold_ms"] = wait(3350)
                check(hits(probes["accept"]) == 1, "3.35-second chord qualifies once")
                old = m.bank
                m.bank = m.io_bank
                row["accepted_state"] = m.byte(meta["vars"]["state"])
                m.bank = old
                check(
                    hits(probes["confirm"]) == 0 and hits(probes["collection"]) == 0,
                    "Qualified chord waits for release",
                )
                m.joy(0, port)
                wait(180)
                check(
                    hits(probes["collection"]) == 0 and hits(probes["confirm"]) == 0,
                    "One still-held button must not trigger restart",
                )
                m.clear()
                wait(850)
                row["after_release_pc"] = hex(m.last_pc)
                row["after_850_hits"] = {k: hits(n) for k, n in probes.items()}
                wait(2000)
                row["after_release_later_pc"] = hex(m.last_pc)
                check(hits(probes["collection"]) > 0, "Both released -> actual collection menu")
                check(
                    hits(probes["confirm"]) == 0 and hits(probes["dispatch"]) == 0,
                    "No accidental game confirmation or collection relaunch",
                )
                row["status"] = "PASS"
            finally:
                row["hits"] = {k: hits(n) for k, n in probes.items()}
                for n in probes.values():
                    m.remove(n)
    except Exception as e:
        row["error"] = str(e)
    print("TIMED", json.dumps(row), flush=True)
    (d / "result.json").write_text(json.dumps(row, indent=2) + "\n")
    return row


jobs = [
    (k, r, port, s)
    for k in a.games
    for r in a.regions
    for port in (1, 2)
    for s in a.staggers
    if s or port == 2
]
t.check(bool(jobs), "Empty matrix")
with ThreadPoolExecutor(max_workers=a.jobs) as ex:
    rows = list(ex.map(run, jobs))
(a.report / "results.json").write_text(
    json.dumps(dict(crt_sha256=t.sha(rom), results=rows), indent=2) + "\n"
)
print("PASS", sum(r["status"] == "PASS" for r in rows), "/", len(rows), flush=True)
raise SystemExit(
    0 if rows and all(r["status"] == "PASS" and not r.get("error") for r in rows) else 1
)
