"""Repeated native exits in one unbroken VICE process per title/region.
All navigation is actual joystick input. Monitor is used for observations
and checkpoints, never to change RAM, the program counter or hardware.
Collection exits run at the configured interval and after the final round.
"""

from pathlib import Path
import vice as t
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
import argparse, json, hashlib, struct, re
from source import overlay
from source.cg_overlay import FLAG, BACK2_RANGES
from rendered_panel import verify

p = argparse.ArgumentParser()
p.add_argument("--rom", type=Path, required=True)
p.add_argument("--vice", required=True)
p.add_argument("--report", type=Path, required=True)
p.add_argument("--video-driver", default="dummy")
p.add_argument("--display", action="store_true")
p.add_argument("--joy-driver", choices=["joystick", "auto", "binary", "text"], default="joystick")
p.add_argument("--collection-every", type=int, default=2)
p.add_argument("--native-only", action="store_true")
p.add_argument("--region", choices=["pal", "ntsc"], required=True)
p.add_argument("--rounds", type=int, default=100)
p.add_argument("--jobs", type=int, default=5)
p.add_argument("--games", nargs="+", choices=list(t.GAMES), default=list(t.GAMES))
a = p.parse_args()
if min(a.rounds, a.collection_every, a.jobs) < 1:
    p.error("Counts must be positive")
if a.native_only and "CG" in a.games:
    p.error("Use --games SG1 SG2 WG WOG with --native-only")
a.report.mkdir()
rom = a.rom.read_bytes()
meta = t.manifest()
assert meta["sha256"] == hashlib.sha256(rom).hexdigest()


def run(k):
    d = a.report / k
    d.mkdir()
    g = t.GAMES[k]
    events = [
        e
        for e in t.CASES
        if e["game"] == k and (not a.native_only or e["id"] not in (6, 7) and e["game"] != "CG")
    ]
    opt = SimpleNamespace(
        vice=str(Path(a.vice).resolve()),
        timeout=45,
        video_driver=a.video_driver,
        display=a.display,
        joy_driver=a.joy_driver,
        region=a.region,
    )
    row = {
        "game": k,
        "region": a.region,
        "status": "FAIL",
        "rounds_requested": a.rounds,
        "collection_every": a.collection_every,
        "native_only": a.native_only,
        "rounds": [],
        "event_exits": 0,
        "collection_exits": 0,
        "cancelled": 0,
    }

    def ck(c, msg):
        assert c, msg

    try:
        with t.session(rom, opt, d) as (m, v, driver):
            row["vice"] = v
            banks = {
                b[3 : 3 + b[2]].decode("ascii", "replace").lower(): int.from_bytes(b[:2], "little")
                for b in m.table(m.request(0x82))
                if len(b) >= 3
            }

            def io(addr, n=1):
                return m.request(
                    0x01, struct.pack("<BHHBH", 0, addr, addr + n - 1, 0, banks["io"])
                )[2:]

            m.text = m.text or t.TextMonitor(m.text_port, 10)
            m.text.errors = re.compile(r"(?im)^(?:ERROR:|Unknown command|Syntax error)")

            def cia():
                r = m.text.command("io $dd00")
                x = re.search(
                    r"ICR:\s*([0-9a-f]+)\s*\(mask:\s*([0-9a-f]+)\)\s*CTRLA:\s*([0-9a-f]+)\s*CTRLB:\s*([0-9a-f]+)",
                    r,
                    re.I,
                )
                y = re.search(r"Timer A:\s*([0-9a-f]+)\s*\(latched\s*([0-9a-f]+)\)", r, re.I)
                ck(x and y, "No CIA2 state")
                return (int(x[2], 16), int(x[3], 16), int(x[4], 16), int(y[2], 16))

            def both():
                m.joy(t.FIRE, 1)
                m.joy(t.FIRE, 2)

            def load():
                t.cassette(m, g)
                t.boot_game(m, k, g)

            def menu():
                ck(m.read(g["loop"], g["loop"] + 15) == menu_sig, "Native menu signature changed")
                if k != "CG":
                    ck(
                        b"COMPETE IN ALL THE EVENTS" in m.read(0x400, 0x7E7),
                        "Native menu text missing",
                    )

            def quit_to(H, target):
                both()
                if target == g["loop"]:
                    info["direct_fire"] = [int(not (io(addr)[0] & 16)) for addr in (0xDC01, 0xDC00)]
                pressed = m.bounded([H["start_hold"]], 40, pattern=(t.FIRE,), clear_after=False)
                ck(pressed == H["start_hold"], "Both pressed but Exit never started")
                m.goto(H["accepted"], H["cancel"])
                ck(m.last_pc == H["accepted"], "Chord rejected")
                if k == "CG":
                    limit = (
                        m.byte(meta["cg_menu_limit"])
                        if H == meta["cg_labels"]["0"]
                        else io(meta["cg_limit"])[0]
                    )
                    ck(m.registers()["X"] == 0, "CG hold not finished")
                else:
                    limit = io(meta["vars"]["limit"])[0]
                    ck(io(meta["vars"]["count"])[0] == limit, "Hold not finished")
                ck(limit == (151 if a.region == "pal" else 181), "Wrong hold duration")
                if target == g["loop"]:
                    info["accepted_frames"] = limit
                if k == "CG" and target == g["loop"]:
                    # Time from release, excluding the intentional Fire hold.
                    m.text.command("stopwatch reset")
                    m.clear()
                    fast = meta["cg_fast"]
                    restart = meta["hold_labels"]["restart"]
                    ck(
                        m.goto(fast["copy"], restart, t.POLL) == fast["copy"],
                        "Unexpected cold start",
                    )

                    def blank():
                        ck(
                            io(0xD011)[0] & 16 == 0 and io(0xD015)[0] == 0,
                            "Video or sprites active during bank copy",
                        )

                    blank()
                    m.advance(60000)
                    blank()
                    snap = d / f"loading-{i}.png"
                    ck(m.screenshot(snap), "Missing transition screenshot")
                    from PIL import Image

                    with Image.open(snap) as image:
                        ck(
                            image.convert("RGB").getbbox() is None,
                            "Visible pixels during menu copy",
                        )
                    ck(
                        m.goto(fast["install"], restart, t.POLL) == fast["install"],
                        "Lost resident installer",
                    )
                    blank()
                    raw = m.request(1, struct.pack("<BHHBH", 0, 0x0A00, 0xCBF4, 0, banks["ram"]))[
                        2:
                    ]
                    info["menu_sha256"] = hashlib.sha256(raw).hexdigest()
                    ck(
                        info["menu_sha256"]
                        == "44fed1f316ce9da078305d684b55eb55694892bef60969ec1ab99ff0d5ed8cc4",
                        "Menu differs from the original decompressor output",
                    )
                    ck(cia()[:2] == (1, 1), "CIA2 interrupt lock missing")
                    ck(m.goto(target, restart, t.POLL) == target, "Wrong menu")
                    cycles = int(
                        re.search(r"Stopwatch:\s*(\d+)", m.text.command("stopwatch")).group(1)
                    )
                    info["release_cycles"] = cycles
                    info["return_ms"] = round(
                        1000 * cycles / (985248 if a.region == "pal" else 1022727)
                    )
                    ck(0 < info["return_ms"] < 1000, "Return exceeds one second")
                    after = d / f"menu-{i}.png"
                    ck(
                        m.screenshot(after) and after.read_bytes() == reference.read_bytes(),
                        "Menu image differs from startup",
                    )
                    return
                # Prevent accidentally selecting an item before the release.
                m.clear()
                if a.native_only and target == g["loop"]:
                    ck(
                        m.goto(target, t.POLL, meta["hold_labels"]["restart"]) == target,
                        "Native return unexpectedly reset the cartridge",
                    )
                else:
                    m.goto(target)

            def cancel(H, hit, i, phase):
                both()
                pressed = m.bounded([H["start_hold"]], 40, pattern=(t.FIRE,), clear_after=False)
                ck(pressed == H["start_hold"], "Both pressed but Exit never started")
                sp = m.registers()["SP"]
                live_stack = m.read(0x101 + sp, 0x1FF)
                zp = m.read(0xFB, 0xFE)
                tramp = m.read(2, 41)
                vic = io(0xD000, 0x2A)
                bank = (3 - (io(0xDD00)[0] & 3)) * 0x4000
                page = vic[0x18]
                if k == "CG" and e["id"] == 36 and m.byte(0x45) >> 4 == 9:
                    page = m.byte(0x45)
                screen = bank + (page >> 4) * 1024
                ptrs = m.read(screen + 0x3F8, screen + 0x3FF)
                ram = m.read(bank, bank + 0x3FFF)
                cia_before = cia()
                m.goto(H["frame"])
                flag = m.byte(FLAG) if k == "CG" else io(meta["overlay_flag"])[0]
                pat = None
                if flag == (1 if k == "CG" else 0x80):
                    ptr = m.byte(screen + 0x3F8)
                    pat = bank + ptr * 64
                    ck(m.read(pat, pat + 127) == overlay.art(), "Overlay art damaged")
                else:
                    ck(
                        flag == (2 if k == "CG" else flag)
                        and (flag == 2 if k == "CG" else flag & 0x40),
                        "Overlay absent",
                    )
                m.goto(H["tick"])
                # Vary cancellation duration from a few native frames to nearly threshold.
                if i % 5 == 0:
                    for _ in range(6):
                        m.advance(60000)
                else:
                    for _ in range(1 + i % 4):
                        m.goto(H["tick"], repeat=True)
                if pat is not None and i % 10 == 0:
                    path = d / f"round-{i:03d}-{phase}-held.png"
                    ck(m.screenshot(path), "Missing held screenshot")
                    verify(path, overlay.art())
                m.clear()
                if k == "CG":
                    m.goto(H["return"])
                    ck(m.read(screen + 0x3F8, screen + 0x3F9) == ptrs[:2], "CG pointers changed")
                    if pat is not None:
                        ck(
                            m.read(pat, pat + 127) == ram[pat - bank : pat - bank + 128],
                            "CG pattern changed",
                        )
                    ck(io(0xDD0E)[0] == cia_before[1], "CG timer changed")
                    for lo, hi, addr in BACK2_RANGES:
                        ck(
                            m.read(addr, addr + hi - lo - 1) == bytes(hi - lo),
                            "CG scratch not cleared",
                        )
                else:
                    m.goto(H["restore_cia"])
                    regs = overlay.VIC_REGS
                    now = io(0xD000, 0x2A)
                    ck(
                        bytes(now[j] for j in regs) == bytes(vic[j] for j in regs),
                        "VIC register restoration",
                    )
                    ck(m.read(screen + 0x3F8, screen + 0x3FF) == ptrs, "Sprite pointers changed")
                    if pat is not None:
                        ck(
                            m.read(pat, pat + 127) == ram[pat - bank : pat - bank + 128],
                            "Sprite pattern changed",
                        )
                    ck(
                        m.read(0xFB, 0xFE) == zp and m.read(2, 41) == tramp,
                        "Scratch memory damaged",
                    )
                    ck(
                        m.registers()["SP"] == sp and m.read(0x101 + sp, 0x1FF) == live_stack,
                        "Live stack damaged",
                    )
                ck(cia() == cia_before, "CIA2 configuration changed")
                if k == "CG":
                    m.goto(hit + 3)
                else:
                    # A delayed mux sample may enter from a later poll or
                    # foreground stub. Check the actual JSR return on stack.
                    m.goto(meta["io_labels"]["return"])
                    sp = m.registers()["SP"]
                    dest = 1 + int.from_bytes(m.read(0x103 + sp, 0x104 + sp), "little")
                    ck(0xDF00 <= dest < 0xDFF9, f"Unexpected wrapper return {dest:04x}")
                    m.goto(dest)
                row["cancelled"] += 1
                return flag

            load()
            if k == "CG":
                reference = d / "initial.png"
                ck(m.screenshot(reference), "No reference menu")
            menu_sig = m.read(g["loop"], g["loop"] + 15)
            menu()
            H = meta["cg_labels"]["1"] if k == "CG" else meta["hold_labels"]
            for i in range(a.rounds):
                e = events[i % len(events)]
                # Each event sees all combinations, including even-sized rosters.
                cycle, slot = divmod(i, len(events))
                mode = "competition" if (cycle + slot) % 2 else "practice"
                if len(events) == 8:
                    slot = (slot + cycle) % 8
                    e = events[slot]
                    mode = "competition" if i % 2 else "practice"
                info = {"round": i + 1, "event": e["id"], "mode": mode}
                if k != "CG":
                    want = 1 + ((cycle // 2 + slot // 2) % 2)
                    info["joysticks"] = want
                    actual = m.byte(0x087D)
                    if actual != want:
                        t.choose(m, k, g, 3 if k == "SG1" else 4)
                        m.goto(g["loop"])
                    ck(m.byte(0x087D) == want, "Joystick choice not applied")
                t.dispatch_event(m, k, g, e, mode, players=(2 if i % 11 == 1 else 1))
                probes = e["probes"]
                if e["id"] == 14 and mode == "practice":
                    m.goto(0x2E4E)
                    m.joy(t.DOWN)
                    m.goto(0x2E4E, repeat=True)
                    m.clear()
                    m.goto(0x2E4E, repeat=True)
                    m.joy(t.FIRE)
                    m.goto(0x2E71)
                    m.clear()
                    probes = [x for x in probes if x not in (0x2E4E, 0x2E71)]
                hit = m.bounded(probes, 32, pattern=(0, t.FIRE, 0, t.LEFT, 0, t.RIGHT))
                ck(hit in probes, "Unreachable native input")
                for port in (1, 2):
                    m.joy(t.FIRE, port)
                    m.goto(hit + 3)
                    m.clear()
                    hit = m.bounded(probes, 50, pattern=(0,))
                    ck(hit in probes, "Single Fire did not return")
                if e["id"] in (6, 7):
                    probes = list(probes) + [0xE330, 0xE641, 0xE64B]
                # Cancel twice: initial and later active native state.
                info["cancel1"] = cancel(H, hit, i, "initial")
                # Swimming has a starter/relay state whose valid poll changes
                # when the scripted Fire starts the race. Stay in its native input
                # loop; the dedicated matrix covers the alternate sport stages.
                if e["id"] not in (6, 7):
                    for mask in (0, t.FIRE, 0, t.LEFT, 0, t.RIGHT, 0):
                        m.joy(mask)
                        m.advance(23000)
                else:
                    m.clear()
                    m.advance(1)
                hit = m.bounded(probes, 160, pattern=(0,))
                ck(hit in probes, "Cannot reach later input at " + hex(m.last_pc))
                info["cancel2"] = cancel(H, hit, i, "active")
                hit = m.bounded(probes, 160, pattern=(0,))
                ck(hit in probes, "Cannot re-enter native input after cancel")
                quit_to(H, g["loop"])
                menu()
                row["event_exits"] += 1
                if k != "CG":
                    ck(m.byte(0x087D) == want, "Joystick count lost")
                if (i + 1) % a.collection_every == 0 or i + 1 == a.rounds:
                    quit_to(meta["cg_labels"]["0"] if k == "CG" else H, t.POLL)
                    row["collection_exits"] += 1
                    t.calibrate(m)
                    load()
                    menu()
                row["rounds"].append(info)
                (d / "progress.json").write_text(json.dumps(row, indent=2))
                print(
                    k,
                    a.region,
                    "round",
                    i + 1,
                    "/",
                    a.rounds,
                    "event",
                    e["id"],
                    "exits",
                    row["event_exits"],
                    row["collection_exits"],
                    "cancelled",
                    row["cancelled"],
                    flush=True,
                )
            row["status"] = "PASS"
    except Exception as exc:
        import traceback

        traceback.print_exc()
        row["error"] = str(exc)
        print(k, a.region, "FAIL", str(exc), flush=True)
        try:
            m.screenshot(d / "fail.png")
        except Exception:
            pass
    finally:
        (d / "progress.json").write_text(json.dumps(row, indent=2))
    return row


with ThreadPoolExecutor(max_workers=a.jobs) as pool:
    rows = list(pool.map(run, a.games))
(a.report / "results.json").write_text(
    json.dumps(
        {
            "crt_sha256": meta["sha256"],
            "region": a.region,
            "scope": "one continuous VICE process per title and region",
            "results": rows,
        },
        indent=2,
    )
)
print("PASS", sum(r["status"] == "PASS" for r in rows), "/", len(rows), flush=True)
raise SystemExit(0 if rows and all(r["status"] == "PASS" for r in rows) else 1)
