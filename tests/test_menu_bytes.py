"""Independent row arithmetic and live cartridge menu tests."""

import argparse
import json
from pathlib import Path
import vice as t
from types import SimpleNamespace

p = argparse.ArgumentParser()
for name in ("rom", "vice", "report"):
    p.add_argument("--" + name, type=Path, required=True)
args = p.parse_args()
rom = args.rom.read_bytes()
digest = t.TARGET
assert t.sha(rom) == digest
args.report.mkdir()
rows = []
for region in ("pal", "ntsc"):
    opt = SimpleNamespace(
        vice=str(args.vice.resolve()),
        timeout=60,
        video_driver="dummy",
        display=False,
        joy_driver="joystick",
        region=region,
    )
    folder = args.report / region
    folder.mkdir()
    with t.session(rom, opt, folder) as (m, *_):
        # First CHIP begins at $8000. Its $8800 page loads at $4000.
        chip = int.from_bytes(rom[16:20], "big")
        assert rom[chip : chip + 4] == b"CHIP" and rom[chip + 12 : chip + 14] == b"\x80\0"
        start = chip + 16 + (0x8800 - 0x8000) + (0x4200 - 0x4000)
        expect = rom[start : start + 243]
        live = m.read(0x4200, 0x42F2)
        # Two absolute-indexed instructions are self-modified by the highlight.
        target = 0x0400 + 6 * 40 + 7
        for opcode in (0xB9, 0x99):
            i = expect.index(bytes([opcode, 255, 255]))
            expect = expect[: i + 1] + target.to_bytes(2, "little") + expect[i + 3 :]
        assert live[:236] == expect[:236], "Relocated menu or row addresses differ"
        first = m.read(0x400, 0x7E7)

        def move(direction, old, new):
            a, s, index, armed = t.cassette_frame(m, direction)
            assert (a, s, index, armed) == (0, direction, new, 1)
            assert t.cassette_frame(m, 0) == (0, 0, new, 1)
            mask = bytearray(first)
            for pos in (0, new):
                for col in range(7, 36):
                    mask[(6 + 2 * pos) * 40 + col] ^= 128
            assert m.read(0x400, 0x7E7) == mask, (region, old, new)

        for n in range(7):
            move(t.DOWN, n, (n + 1) % 7)
        for n in range(7):
            move(t.UP, (-n) % 7, (-n - 1) % 7)
        for n in range(19):
            assert t.cassette_frame(m, t.DOWN)[2] == (1 if n < 18 else 2)
        assert t.cassette_frame(m, 0)[2] == 2
        rows.append(dict(region=region, status="PASS", row_transitions=14, repeat=True))
        print(rows[-1], flush=True)
(args.report / "results.json").write_text(
    json.dumps(dict(crt_sha256=digest, results=rows), indent=2)
)
