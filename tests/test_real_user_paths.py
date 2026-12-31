"""Independent fixed-time input; observe actual menu effects, not merely poll hits."""

from pathlib import Path
import vice as t
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
import os
import argparse, json, struct

P = argparse.ArgumentParser()
P.add_argument("--rom", type=Path, required=True)
P.add_argument("--vice", required=True)
P.add_argument("--report", type=Path, required=True)
P.add_argument("--games", nargs="+", choices=list(t.GAMES), default=list(t.GAMES))
P.add_argument("--regions", nargs="+", choices=["pal", "ntsc"], default=["pal", "ntsc"])
P.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
P.add_argument(
    "--scenario",
    nargs="+",
    choices=["one", "eight", "keyboard"],
    default=["one", "eight", "keyboard"],
)
A = P.parse_args()
A.report.mkdir()
rom = A.rom.read_bytes()
meta = t.manifest()
t.check(meta["sha256"] == t.sha(rom), "Incorrect exact-build CRT")


def run(job):
    key, region, scenario = job
    g = t.GAMES[key]
    d = A.report / f"{key}-{region}-{scenario}"
    d.mkdir()
    row = dict(game=key, region=region, scenario=scenario, status="FAIL", steps=[])
    opt = SimpleNamespace(
        vice=str(Path(A.vice).resolve()),
        timeout=35,
        video_driver="dummy",
        display=False,
        joy_driver="joystick",
        region=region,
    )

    def ok(label, cond=True):
        t.check(cond, label)
        row["steps"].append(label)
        print(key, region, scenario, label, flush=True)

    try:
        with t.session(rom, opt, d) as (m, v, driver):
            row["vice"] = v
            row["driver"] = driver
            # Raster-clock elapsed emulated time. Keep each step smaller than a frame;
            # the monitor breakpoint must never determine the press duration.
            lines, cpl, hz = (312, 63, 985248) if region == "pal" else (263, 65, 1022727)
            total = lines * cpl

            def cycles():
                r = m.registers()
                t.check(
                    r.get("LIN") is not None and r.get("CYC") is not None,
                    "No raster timing registers",
                )
                t.check(
                    0 <= r["LIN"] < lines and 0 <= r["CYC"] <= cpl,
                    "Unexpected raster geometry " + str(r),
                )
                return r["LIN"] * cpl + r["CYC"]

            def wait(ms):
                goal = round(ms * hz / 1000)
                elapsed = 0
                old = cycles()
                while elapsed < goal:
                    m.advance(max(1, min(1000, (goal - elapsed) // 2)))
                    new = cycles()
                    delta = (new - old) % total
                    t.check(delta > 0, "No emulated time elapsed")
                    elapsed += delta
                    old = new
                return elapsed

            def pulse(mask, ms=80, settle=180, port=2):
                m.joy(mask, port)
                duration = wait(ms)
                m.clear()
                wait(settle)
                t.check(abs(duration / hz - ms / 1000) < 0.012, "Press duration not as specified")

            def watch(addr):
                return int.from_bytes(
                    m.request(
                        0x12, struct.pack("<HHBBBBB", addr, addr, 0, 1, 4, 0, 0), response=0x11
                    )[:4],
                    "little",
                )

            def count(n):
                return int.from_bytes(
                    m.request(0x11, struct.pack("<I", n), response=0x11)[13:17], "little"
                )

            def act(label, addr, fn, expected=1):
                n = watch(addr)
                try:
                    fn()
                    hits = count(n)
                    ok(label + f" [hits={hits}]", hits == expected)
                finally:
                    m.remove(n)

            def select(choice, ms=75):
                m.clear()
                m.goto(g["loop"])
                pos = 0x27 if key == "CG" else 0x30
                for _ in range(16):
                    cur = m.byte(pos)
                    if cur == choice:
                        break
                    pulse(t.DOWN, 80, 200)
                    expected = (cur + 1) % (m.byte(0x31) + 1) if key != "CG" else cur + 1
                    ok(
                        "one Down -> one row",
                        m.byte(pos) == expected or (key == "CG" and m.byte(pos) == 0),
                    )
                ok("selected expected row", m.byte(pos) == choice)
                act("one short Fire -> one confirmation", g["ret"], lambda: pulse(t.FIRE, ms, 450))

            # Fresh cassette: exercise real pulses at arbitrary raster phase, then
            # verify actual loaded title. Session's health/calibration uses checkpoints.
            m.clear()
            wait(111)
            for i in range(g["f"]):
                pulse(t.DOWN, 77, 123)
                ok("cassette cursor " + str(i + 1), m.byte(0x42EC) == i + 1)
            act("cassette Fire dispatches once", 0x4100, lambda: pulse(t.FIRE, 74, 850))
            ok("cassette selected intended title", m.byte(0xFC) == g["f"])
            m.goto(0xC637)
            m.clear()
            wait(100)
            # Actual title prompt continues to the original boot; use fixed pulse and
            # observe native menu title return, not the Fire routine return count.
            pulse(t.FIRE, 80, 400)
            t.boot_game(m, key, g)
            m.clear()
            wait(150)
            m.goto(g["loop"])
            ok("title reached main menu")
            # Verify movement both directions, no spontaneous menu confirmation,
            # and repeated neutral does not alter selection.
            pos = 0x27 if key == "CG" else 0x30
            before = m.byte(pos)
            pulse(t.DOWN, 85, 180)
            ok("root Down exactly one", m.byte(pos) == before + 1)
            pulse(t.UP, 100, 250)
            ok(
                f"root Up restored initial row (expected={before}, observed={m.byte(pos)})",
                m.byte(pos) == before,
            )
            wait(160)
            ok("neutral cursor stable", m.byte(pos) == before)
            if key == "WOG" and m.byte(0x087F) == 0:
                select(6)
                m.goto(g["loop"])
                ok("travelogue toggle", m.byte(0x087F) != 0)
            select(g["compete"], 65)
            count_addr = 0x10 if key == "CG" else 0x081E
            after = (
                0x13A6
                if key == "CG"
                else {"SG1": 0x37AB, "SG2": 0x3F0B, "WG": 0x3F0B, "WOG": 0x3F4B}[key]
            )
            # Normal short Down+Fire before any player must be ignored.
            t.ready_name(m, key, g, 0)
            if key == "CG":
                trace = []

                def capture():
                    r = m.read(0x3F27, 0x3F29)
                    trace.append(
                        [hex(m.last_pc or 0), r.hex(), m.byte(0x1B74), m.byte(0x10), m.byte(0x24)]
                    )

                before_guard = watch(meta["cg_labels"]["0"]["guard_init"])
                n = watch(g["confirm"])
                try:
                    m.joy(t.DOWN | t.FIRE, 2)
                    for _ in range(9):
                        wait(10)
                        capture()
                    m.clear()
                    for _ in range(35):
                        wait(10)
                        capture()
                    row["name_chord_trace"] = trace
                    row["guard_hits"] = count(before_guard)
                    row["confirm_hits"] = count(n)
                    ok("cannot finish before first player", count(n) == 0)
                finally:
                    m.remove(n)
                    m.remove(before_guard)
            else:
                act(
                    "cannot finish before first player",
                    g["confirm"],
                    lambda: pulse(t.DOWN | t.FIRE, 83, 200),
                    0,
                )
            ok(
                "no player before first acceptance",
                m.byte(count_addr) == 0 and t.name_length(m, key) == 0,
            )
            addresses = []
            n = 1 if scenario == "one" else 8 if scenario == "eight" else 2

            def keytap(row_, col, ms=78):
                m.request(0x74, struct.pack("<BBBH", row_, col, 1, 0))
                wait(ms)
                m.request(0x74, struct.pack("<BBBH", row_, col, 0, 0))
                wait(150)

            for i in range(n):
                t.ready_name(m, key, g, i)
                ok(f"correct suggested name {i + 1}", m.byte(count_addr) == i)
                addr = t.name_address(m, key)
                record = addr if key == "CG" else 0x800 + 32 * i
                if scenario == "keyboard" and i == 0:
                    for j, (letter, r, c) in enumerate(
                        [("A", 1, 2), ("L", 5, 2), ("E", 1, 6), ("X", 2, 7)], 1
                    ):
                        keytap(r, c)
                        ok("typed " + letter, t.name_length(m, key) == j)
                        if j == 1:
                            ok("suggestion fully replaced", m.read(addr, addr + 7) == b"A       ")
                    ok("manual name replaced suggestion", m.read(addr, addr + 3) == b"ALEX")
                    keytap(0, 0)
                    ok("Delete", t.name_length(m, key) == 3)
                    keytap(2, 7)
                    ok("retype X", t.name_length(m, key) == 4)
                    name = b"ALEX"
                else:
                    name = ("PLAYER %d" % (i + 1)).encode()
                addresses.append((record, name))
                if scenario == "keyboard" and i == 1:
                    act("keyboard Return accepts suggestion", g["confirm"], lambda: keytap(0, 1))
                else:
                    act(
                        "short name Fire accepts once",
                        g["confirm"],
                        lambda: pulse(t.FIRE, 70 if i % 2 == 0 else 115, 250),
                    )
                m.goto(g["flag"])
                act("short flag Fire confirms once", after, lambda: pulse(t.FIRE, 75, 300))
                if i < 7:
                    t.ready_name(m, key, g, i + 1)
                    ok("one stored player", m.byte(count_addr) == i + 1)
                else:
                    m.goto(g["loop"])
                ok("native player record correct", m.read(record, record + len(name) - 1) == name)
            if n < 8:
                t.ready_name(m, key, g, n)
                if scenario == "keyboard":
                    keytap(0, 0)
                    ok("Delete dismisses suggestion", t.name_length(m, key) == 0)
                    act("blank keyboard Return finishes", g["confirm"], lambda: keytap(0, 1))
                else:
                    act(
                        "short Down+Fire finishes",
                        g["confirm"],
                        lambda: pulse(t.DOWN | t.FIRE, 85, 350),
                    )
            m.goto(g["loop"])
            for addr, name in addresses:
                row.setdefault("before_yes", []).append(
                    {
                        "addr": hex(addr),
                        "name": name.decode(),
                        "actual": m.read(addr, addr + len(name) - 1).hex(),
                    }
                )
                ok(
                    "saved player before roster confirmation",
                    m.read(addr, addr + len(name) - 1) == name,
                )
            select(0, 85)
            ok("native player count retained", m.byte(0x81D if key == "CG" else 0x81E) == n)
            row["roster_verified"] = "PASS"
            row["status"] = "PASS"
    except Exception as ex:
        row["status"] = "FAIL"
        row["error"] = f"{type(ex).__name__}: {ex}"
        try:
            row["pc"] = hex(m.last_pc)
            m.screenshot(d / "failure.png")
        except Exception:
            pass
    (d / "result.json").write_text(json.dumps(row, indent=2) + "\n")
    print("PATH_RESULT", json.dumps(row), flush=True)
    return row


jobs = [(k, r, s) for k in A.games for r in A.regions for s in A.scenario]
t.check(bool(jobs), "Empty test matrix")
with ThreadPoolExecutor(max_workers=A.jobs) as pool:
    rows = list(pool.map(run, jobs))
(A.report / "results.json").write_text(
    json.dumps({"crt_sha256": t.sha(rom), "results": rows}, indent=2) + "\n"
)
print("PASS", sum(r["status"] == "PASS" for r in rows), "/", len(rows))
raise SystemExit(
    0 if bool(rows) and all(r["status"] == "PASS" and not r.get("error") for r in rows) else 1
)
