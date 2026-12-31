"""Check the Exit panel, cancellation, progress and release in the four text-menu games."""

from pathlib import Path
import vice as t
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
import struct, json, argparse, hashlib
from source import overlay
from rendered_panel import verify

p = argparse.ArgumentParser()
p.add_argument("--mode", choices=("practice", "competition"), default="practice")
p.add_argument("--rom", type=Path, required=True)
p.add_argument("--report", type=Path, required=True)
p.add_argument("--events", nargs="+", type=int)
p.add_argument("--jobs", type=int, default=4)
p.add_argument("--vice", required=True)
p.add_argument("--region", choices=["pal", "ntsc"], default="pal")
a = p.parse_args()
a.report.mkdir()
meta = t.manifest()
rom = a.rom.read_bytes()
assert hashlib.sha256(rom).hexdigest() == meta["sha256"]
H = meta["hold_labels"]
V = meta["vars"]


def check(c, msg):
    if not c:
        raise AssertionError(msg)


def test(e):
    k = e["game"]
    g = t.GAMES[k]
    d = a.report / f"{e['id']:02}"
    d.mkdir()
    row = {"mode": a.mode, "game": k, "id": e["id"], "event": e["name"], "status": "FAIL"}
    opt = SimpleNamespace(
        vice=str(Path(a.vice).resolve()),
        timeout=40,
        video_driver="dummy",
        display=False,
        joy_driver="joystick",
        region=a.region,
    )
    try:
        with t.session(rom, opt, d) as (m, v, driver):
            banks = {
                b[3 : 3 + b[2]].decode("ascii", "replace").lower(): int.from_bytes(b[:2], "little")
                for b in m.table(m.request(0x82))
                if len(b) >= 3
            }

            def io(addr, n=1):
                return m.request(
                    0x01, struct.pack("<BHHBH", 0, addr, addr + n - 1, 0, banks["io"])
                )[2:]

            def ib(addr):
                return io(addr)[0]

            t.cassette(m, g)
            t.boot_game(m, k, g)
            t.dispatch_event(m, k, g, e, a.mode)
            probes = e["probes"]
            if e["id"] == 14 and a.mode == "competition":
                probes = [p for p in probes if p not in (0x2E4E, 0x2E71)]
            if e["id"] == 14 and a.mode == "practice":
                m.goto(0x2E4E)
                m.joy(t.DOWN)
                m.goto(0x2E4E, repeat=True)
                m.clear()
                m.goto(0x2E4E, repeat=True)
                check(m.byte(0x21) == 1, "Fencing practice option failed")
                m.joy(t.FIRE)
                m.goto(0x2E71)
                m.clear()
                probes = [p for p in probes if p not in (0x2E4E, 0x2E71)]
            hit = m.bounded(probes, 32, pattern=(0, t.FIRE, 0, t.LEFT, 0, t.RIGHT))
            check(hit in probes, "Did not reach sport poll")
            # Actual early event polls may have the VIC screen intentionally disabled.
            # Wait for a genuine visible poll instead of claiming a blank-screen sprite.
            for _ in range(25):
                if ib(0xD011) & 16:
                    break
                m.advance(35000)
                hit = m.bounded(probes, 20, pattern=(0, t.FIRE, 0, t.LEFT, 0, t.RIGHT))
                check(hit in probes, "No visible native poll")
            check(ib(0xD011) & 16, "No visible native poll")
            m.clear()
            m.joy(t.FIRE, 1)
            m.joy(t.FIRE, 2)
            m.goto(H["start_hold"])
            # Snapshot actual screen and memory at hold entry. No debugger writes.
            vic = io(0xD000, 0x29)
            saved_regs = bytes(vic[i] for i in overlay.VIC_REGS)
            bank = (3 - (ib(0xDD00) & 3)) * 0x4000
            screen = bank + (vic[0x18] >> 4) * 1024
            old_ptr = m.read(screen + 0x3F8, screen + 0x3FF)
            ram_bank = m.read(bank, bank + 0x3FFF)
            zp = m.read(0xFB, 0xFE)
            sp = m.registers()["SP"]
            stack = m.read(0x101 + sp, 0x1FF)
            tramp = m.read(2, 44)
            m.screenshot(d / "before.png")
            m.goto(H["frame"])
            flag = ib(meta["overlay_flag"])
            check(flag == 0x80, "Sprite overlay unavailable, flag=" + hex(flag))
            ptr = m.byte(screen + 0x3F8)
            pat = bank + ptr * 64
            check(m.byte(screen + 0x3F9) == ptr + 1, "Second sprite missing")
            check(m.read(pat, pat + 127) == overlay.art(), "Full two-sprite art not installed")
            check(ib(0xD015) & 3 == 3, "Sprites not enabled")
            check(
                ib(0xD01C) & 3 == 3
                and ib(0xD025) & 15 == 0
                and ib(0xD026) & 15 == 7
                and ib(0xD027) & 15 == 1
                and ib(0xD028) & 15 == 1,
                "Not black/white/yellow",
            )
            check(io(0xD000, 4) == bytes([136, 128, 184, 128]), "Panel not centered")
            row["contrast"] = "PASS"
            m.goto(H["tick"])
            m.goto(H["tick"], repeat=True)
            check(m.screenshot(d / "hold.png"), "No rendered screenshot")
            row["hold_pixels"] = verify(d / "hold.png", overlay.art())
            # Run half the hold through actual CPU frames; the fill bytes must change.
            target = H["accepted"]
            m.bounded([target], 5, pattern=(t.FIRE,), count=60000, clear_after=False)
            check(ib(V["count"]) > 30, "Hold did not advance")
            mid = m.read(pat + 48, pat + 56)
            check(mid != overlay.art()[48:57], "No progress")
            m.screenshot(d / "progress.png")
            # Before cancellation, verify graphics RAM and visual register restoration.
            m.clear()
            m.goto(H["restore_cia"])
            vic2 = io(0xD000, 0x29)
            check(
                bytes(vic2[i] for i in overlay.VIC_REGS) == saved_regs, "VIC regs did not restore"
            )
            check(
                m.read(screen + 0x3F8, screen + 0x3FF) == old_ptr, "Sprite pointers did not restore"
            )
            check(
                m.read(pat, pat + 127) == ram_bank[pat - bank : pat - bank + 128],
                "Pattern backup did not restore",
            )
            check(m.read(0xFB, 0xFE) == zp, "ZP scratch did not restore")
            check(m.read(2, 44) == tramp, "RAM trampoline did not restore")
            check(m.read(0x101 + sp, 0x1FF) == stack, "Live stack changed")
            check(m.registers()["SP"] == sp, "Stack imbalance")
            row.update(
                cancel_restore="PASS",
                mid_progress=mid.hex(),
                bank=hex(bank),
                pattern=hex(pat),
                status="PASS",
            )
            # A multiplexed read can enter through a later hook or a foreground
            # check. Follow the actual JSR return on the stack.
            m.goto(meta["io_labels"]["return"])
            sp = m.registers()["SP"]
            target = 1 + int.from_bytes(m.read(0x103 + sp, 0x104 + sp), "little")
            check(0xDF00 <= target < 0xDFF9, "Unexpected I/O2 return address")
            m.goto(target)
            m.screenshot(d / "resumed.png")
            check(m.bounded(probes, 40, pattern=(0,)) in probes, "Missing poll after cancel")
            m.joy(t.FIRE, 1)
            m.joy(t.FIRE, 2)
            m.goto(H["start_hold"])
            # Native display bank/screen can legitimately change between holds.
            # Observe the actual second hold, not the first hold's pointer address.
            bank = (3 - (ib(0xDD00) & 3)) * 0x4000
            screen = bank + (ib(0xD018) >> 4) * 1024
            row["second_visible"] = bool(ib(0xD011) & 16)
            row["second_sp"] = m.registers()["SP"]
            m.goto(H["frame"])
            flag2 = ib(meta["overlay_flag"])
            ptr = m.byte(screen + 0x3F8)
            pat = bank + ptr * 64
            row["second_flag"] = flag2
            row["second_pattern"] = hex(pat)
            m.goto(H["accepted"])
            m.goto(H["release_wait"])
            if flag2 == 0x80:
                check(
                    m.read(pat, pat + 127) == overlay.art(True),
                    "LET GO art mismatch at " + hex(pat),
                )
                m.advance(15000)
                check(m.screenshot(d / "release.png"), "No release screenshot")
                row["release_pixels"] = verify(d / "release.png", overlay.art(True), True)
            else:
                check(flag2 & 0x40 and ib(0xD020) & 15 == 5, "Qualified fallback is not green")
                row["release_fallback"] = "PASS"
            m.joy(0, 1)
            m.goto(H["release_wait"], repeat=True)
            if flag2 == 0x80:
                check(
                    m.read(pat, pat + 127) == overlay.art(True),
                    "Panel disappeared on partial release",
                )
            else:
                check(ib(0xD020) & 15 == 5, "Qualified border disappeared on partial release")
            m.clear()
            m.goto(g["loop"])
            row["release_restore"] = "PASS"
    except Exception as e:
        row["error"] = str(e)
        row["status"] = "FAIL"
    print(json.dumps(row), flush=True)
    return row


with ThreadPoolExecutor(max_workers=a.jobs) as pool:
    r = list(
        pool.map(
            test,
            [e for e in t.CASES if e["game"] != "CG" and (not a.events or e["id"] in a.events)],
        )
    )
(a.report / "results.json").write_text(
    json.dumps({"crt_sha256": meta["sha256"], "region": a.region, "results": r}, indent=2)
)
print("PASS", sum(x["status"] == "PASS" for x in r), "/", len(r))

raise SystemExit(0 if r and all(x["status"] == "PASS" and not x.get("error") for x in r) else 1)
