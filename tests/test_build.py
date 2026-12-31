"""Check the 6502 instruction stream, cartridge layout and installer in isolation."""

import argparse
import json
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import patch
from source import overlay
from source.assembler import Asm, OPS


# Record the checked targets, avoiding duplicates when the builder reuses a routine.
checked = set()
encode = Asm.bytes


def checked_bytes(self):
    raw = encode(self)
    starts = {pc for pc, op, mode, value in self.records if mode != "data"}
    cursor = 0
    for pc, op, mode, value in self.records:
        if mode == "data":
            cursor += len(value)
            continue
        assert raw[cursor] == op
        if mode == "rel":
            dest = pc + 2 + struct.unpack_from("b", raw, cursor + 1)[0]
            assert dest == self.resolve(value) and dest in starts, (hex(pc), value, hex(dest))
            checked.add(("branch", pc, dest))
        if op in (0x20, 0x4C):
            dest = struct.unpack_from("<H", raw, cursor + 1)[0]
            assert dest == self.resolve(value)
            if isinstance(value, str):
                assert dest in starts, (hex(pc), value, hex(dest))
            checked.add(("call" if op == 0x20 else "jump", pc, dest))
        cursor += 1 if mode in ("imp", "acc") else 3 if mode in ("abs", "abx", "aby", "ind") else 2
    assert cursor == len(raw)
    return raw


def check_build(original):
    assert len(OPS) == 151
    checked.clear()
    Asm.bytes = checked_bytes
    try:
        # The overlay embeds this routine at import time, before instrumentation.
        overlay.ram_access().bytes()
        image = patch.build(original)
    finally:
        Asm.bytes = encode
    assert patch.sha(image) == patch.TARGET
    assert len(image) == len(original) == patch.SIZE
    offset = int.from_bytes(original[16:20], "big")
    assert original[:offset] == image[:offset]
    banks = set()
    while offset < len(image):
        header = original[offset : offset + 16]
        assert header == image[offset : offset + 16] and header[:4] == b"CHIP"
        end = offset + int.from_bytes(header[4:8], "big")
        assert end - offset == 16 + int.from_bytes(header[14:16], "big")
        if image[offset + 16 : end] != original[offset + 16 : end]:
            banks.add(int.from_bytes(header[10:12], "big"))
        offset = end
    assert offset == len(image) and banks == {0, 42, 46, 47, 48, 49, 50, 51, 52}
    assert Asm(0x1000).label("a").a("lda", 0xDC00).i("and", 16).br(
        "beq", "a"
    ).ret().bytes() == bytes.fromhex("ad00dc2910f0f960")
    for invalid in [
        lambda: Asm(0).label("a").label("a"),
        lambda: Asm(0).br("beq", 130).bytes(),
        lambda: Asm(0xFFFF).i("lda", 1),
        lambda: Asm(0).i("lda", 256).bytes(),
    ]:
        try:
            invalid()
        except (AssertionError, ValueError, OverflowError):
            continue
        raise AssertionError("Invalid assembly was accepted")

    return {kind: sum(k == kind for k, _, _ in checked) for kind in ("branch", "call", "jump")}


def check_installer(original):
    passed = []
    with TemporaryDirectory(prefix="Epyx Games ") as temp:
        folder = Path(temp)
        output = folder / patch.OUTPUT
        raw = folder / "Original game.CRT"
        archive = folder / "epyxgames_crt.zip"

        def run(name, source, valid=False, optimized=False):
            before = source.read_bytes() if source.exists() else None
            prior = output.read_bytes() if output.is_file() else None
            cmd = [sys.executable, "-B"]
            if optimized:
                cmd.append("-O")
            cmd += [str(ROOT / "patch.py"), str(source)]
            result = subprocess.run(cmd, cwd=folder, capture_output=True, timeout=60)
            assert (source.read_bytes() if source.exists() else None) == before, name
            assert (result.returncode == 0) == valid, (name, result.stderr)
            assert b"Traceback" not in result.stderr, (name, result.stderr)
            if valid:
                assert patch.sha(output.read_bytes()) == patch.TARGET, name
            else:
                assert (output.read_bytes() if output.is_file() else None) == prior, name
            passed.append(name)

        run("missing input", raw)
        changed = original[:-1] + bytes([original[-1] ^ 1])
        for label, data in [
            ("empty", b""),
            ("truncated", original[:-1]),
            ("changed byte", changed),
        ]:
            raw.write_bytes(data)
            run(label, raw)
        raw.write_bytes(original)
        other = folder / "original.bin"
        other.write_bytes(original)
        run("wrong extension", other)
        archive.write_bytes(b"not a ZIP")
        run("corrupt archive", archive)
        for label, items in [
            ("no CRT", []),
            ("two CRTs", [original, original]),
            ("short CRT", [original[:-1]]),
            ("modified CRT", [changed]),
            ("nested CRT", [original]),
        ]:
            with ZipFile(archive, "w", compression=ZIP_DEFLATED) as z:
                z.writestr("readme.txt", "Additional entry")
                for i, data in enumerate(items):
                    z.writestr(f"Games/file {i}.CRT", data)
            run(label, archive, valid=items == [original])
        run("repeat installation", raw, True)
        run("patched input", output)
        output.unlink()
        output.write_bytes(b"existing file")
        run("protect existing output", raw)
        output.unlink()
        output.mkdir()
        run("protect directory", raw)
        output.rmdir()
        run("raw CRT", raw, True)
        output.unlink()
        run("optimized Python", archive, True, optimized=True)
        output.unlink()
        # Exercise the default ZIP path in a private copy of the distributable files.
        shutil.copyfile(ROOT / "patch.py", folder / "patch.py")
        shutil.copytree(
            ROOT / "source", folder / "source", ignore=shutil.ignore_patterns("__pycache__")
        )
        subprocess.run(
            [sys.executable, "-B", folder / "patch.py"], cwd=ROOT, check=True, timeout=60
        )
        assert patch.sha(output.read_bytes()) == patch.TARGET
        passed.append("default archive")
    return passed


def main():
    if not __debug__:
        raise SystemExit("Run tests without -O or PYTHONOPTIMIZE.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    args.report.mkdir()
    data = patch.read_source(args.original)
    result = dict(
        crt_sha256=patch.TARGET,
        targets=check_build(data),
        passed=check_installer(data),
        status="PASS",
    )
    (args.report / "results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(result)


if __name__ == "__main__":
    main()
