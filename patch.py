#!/usr/bin/env python3
"""Add joystick controls to John64's Epyx Games Collection for EasyFlash."""

import argparse
import hashlib
from pathlib import Path
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

from source import build

ORIGINAL = "9be3b4ea013bf74efd143878a57d9a964fc46d2245c3d859e1c9fa4ca2404222"
TARGET = "f9271d9d15ad84726abe72c043380d5344f78cebad2c14d7c62ae347a62ef435"
SIZE = 935776
OUTPUT = "epyxgames_joystick.crt"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_source(path):
    if path.suffix.lower() == ".zip":
        with ZipFile(path) as archive:
            items = [
                item
                for item in archive.infolist()
                if not item.is_dir() and item.filename.lower().endswith(".crt")
            ]
            if len(items) != 1 or items[0].file_size != SIZE:
                raise ValueError("Expected one original CRT in the ZIP.")
            data = archive.read(items[0])
    elif path.suffix.lower() == ".crt":
        if path.stat().st_size != SIZE:
            raise ValueError("Unexpected CRT size.")
        data = path.read_bytes()
    else:
        raise ValueError("Choose epyxgames_crt.zip or epyxgames.crt.")
    if sha(data) != ORIGINAL:
        raise ValueError("Unsupported CRT. Use the unmodified EasyFlash collection from 2012.")
    return data


def apply(path):
    original = read_source(path)
    result = build(original)
    if sha(result) != TARGET:
        raise ValueError("Build verification failed. No file was written.")
    output = path.with_name(OUTPUT)
    if output.exists():
        if output.is_file() and output.stat().st_size == SIZE and output.read_bytes() == result:
            print("Already verified", output)
            return
        raise FileExistsError(f"Will not overwrite {output}")
    with output.open("xb") as stream:
        stream.write(result)
    if output.read_bytes() != result:
        raise OSError(f"Could not verify {output}")
    print("Created", output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version="Epyx Games Joystick Patch 1.0")
    parser.add_argument(
        "source",
        type=Path,
        nargs="?",
        default=Path(__file__).with_name("epyxgames_crt.zip"),
        help="Original ZIP or CRT (default: epyxgames_crt.zip)",
    )
    args = parser.parse_args()
    try:
        apply(args.source)
    except (OSError, ValueError, BadZipFile, RuntimeError, EOFError, ZlibError) as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
