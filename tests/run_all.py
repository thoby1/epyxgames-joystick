#!/usr/bin/env python3
"""Build a private CRT, run the regression suite and verify coverage."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import vice
import patch
from coverage_checks import HELD, MOVING, REGIONS, validate

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def suites(mux=False):
    """Each row selects an individual test, its options and its input model."""
    yield "build", "build", [], False
    for name, script in [
        ("menu_bytes", "menu_bytes"),
        ("menu_sites", "menu_sites"),
        ("docs", "docs"),
        ("players", "real_user_paths"),
        ("guard", "menu_guard_replay"),
        ("timed", "timed_menu_quit"),
        ("results", "result_quit"),
        ("view", "information"),
        ("rolling_exit", "rolling_exit"),
        ("swim", "swim_race"),
        ("long", "long_fire"),
        ("compare", "single_fire"),
    ]:
        yield name, script, [], False
    for reg in REGIONS:
        region = ["--region", reg]
        for prefix, script, flags in [
            ("live", "live_sites", []),
            ("winter", "winter_reentry", []),
            ("log", "log_rolling", []),
            ("cg", "cg_overlay", ["--video-driver", "dummy"]),
            ("sid", "cg_sid_resume", ["--video-driver", "dummy"]),
            ("practice", "overlay_exact", ["--mode", "practice"]),
            ("competition", "overlay_exact", ["--mode", "competition"]),
            ("raster", "raster_background", []),
            ("moving", "raster_background", ["--active", "--events", *sorted(MOVING)]),
            ("hold", "raster_background", ["--active", "--hold", "--events", *sorted(HELD)]),
        ]:
            yield prefix + reg, script, region + flags, False
        yield (
            "standard-" + reg,
            "exit_endurance",
            region + ["--rounds", 100, "--collection-every", 10],
            False,
        )
    if mux:
        yield "mux", "information", [], True
        yield "rolling_mux", "rolling_exit", [], True
        yield "swim_mux", "swim_race", [], True
        for reg in REGIONS:
            yield (
                "mux-" + reg,
                "exit_endurance",
                ["--region", reg, "--rounds", 32, "--collection-every", 16],
                True,
            )


def run(task, work, original, standard, diagnostic):
    name, script, flags, use_mux = task
    cmd = [sys.executable, "-B", "-u", HERE / f"test_{script}.py", "--report", work / name]
    if script in {"build", "live_sites", "menu_sites", "single_fire"}:
        cmd.extend(["--original", original])
    if script != "build":
        cmd.extend(["--rom", work / patch.OUTPUT, "--vice", diagnostic if use_mux else standard])
    log = work / f"{name}.log"
    print(f"Running {name}", flush=True)
    with log.open("xb") as out:
        result = subprocess.run(cmd + list(map(str, flags)), stdout=out, stderr=subprocess.STDOUT)
    if result.returncode:
        print(f"FAILED {name} (see {log})", flush=True)
    return result.returncode == 0


def executable(parser, path):
    match = shutil.which(str(path))
    if not match:
        parser.error(f"Cannot find executable {path}. Supply a path or use --build-only.")
    return Path(match).resolve()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--original", type=Path, default=ROOT / "epyxgames_crt.zip", help="Original ZIP or CRT"
    )
    parser.add_argument("--vice", default="x64sc", help="Standard x64sc executable")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--mux-vice", help="Also test a separate multiplexed-input VICE build")
    group.add_argument(
        "--build-only", action="store_true", help="Run offline build and installer checks only"
    )
    parser.add_argument("--report", type=Path, help="Create a new results directory at this path")
    args = parser.parse_args()
    standard = diagnostic = None
    if not args.build_only:
        standard = executable(parser, args.vice)
        if args.mux_vice:
            diagnostic = executable(parser, args.mux_vice)
            if diagnostic.samefile(standard):
                parser.error("The two VICE builds must be different.")
        try:
            import numpy  # noqa: F401
            from PIL import Image  # noqa: F401
        except ImportError:
            parser.error(
                "Install the test dependencies with python3 -m pip install -r tests/requirements.txt"
            )
    original = args.original.resolve()
    try:
        data = patch.read_source(original)
        if args.report:
            work = args.report.resolve()
            work.mkdir(parents=True, mode=0o700)
        else:
            base = ROOT / "test-runs"
            base.mkdir(exist_ok=True)
            work = Path(tempfile.mkdtemp(prefix="run-", dir=base))
    except (OSError, ValueError, patch.BadZipFile, patch.ZlibError, RuntimeError, EOFError) as exc:
        parser.error(str(exc))
    print("Local results", work, flush=True)
    if not args.build_only:
        result = patch.build(data)
        if patch.sha(result) != vice.TARGET:
            raise SystemExit("Incorrect CRT build")
        with (work / patch.OUTPUT).open("xb") as file:
            file.write(result)
    tasks = list(suites(bool(diagnostic)))
    if args.build_only:
        tasks = tasks[:1]
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    failed = []
    for task in tasks:
        if not run(task, work, original, standard, diagnostic):
            failed.append(task[0])
    if failed:
        raise SystemExit("Failed checks: " + ", ".join(failed))
    validate(work, mux=bool(diagnostic), build_only=args.build_only)


if __name__ == "__main__":
    main()
