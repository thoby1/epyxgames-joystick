"""Validate the case matrix and the actual controller readings for a single run."""

import json
from itertools import product

import vice as t
from test_information import SCREENS

REGIONS = ("pal", "ntsc")
MODES = ("practice", "competition")
EVENTS = set(range(1, 38))
MOVING = {9, 11, 12, 13, 15, 16, 25, 28, 29, 30, 34, 35, 36, 37}
HELD = {9, 11, 13, 16, 28, 29, 30, 36}


def check_rounds(rows, model, region):
    rounds, interval = (100, 10) if model == "standard" else (32, 16)
    for row in rows:
        game = row["game"]
        assert row["region"] == region and row["rounds_requested"] == rounds
        assert row["event_exits"] == rounds and row["collection_every"] == interval
        assert row["collection_exits"] == rounds // interval and row["cancelled"] == 2 * rounds
        history = row["rounds"]
        assert [x["round"] for x in history] == list(range(1, rounds + 1))
        events = {e["id"] for e in t.CASES if e["game"] == game}
        configs = (None,) if game == "CG" else (1, 2)
        observed = {(x["event"], x["mode"], x.get("joysticks")) for x in history}
        expected = set(product(events, MODES, configs))
        assert observed == expected, (game, model, region, expected ^ observed)
        for item in history:
            assert item["direct_fire"] == [int(model == "standard"), 1], (model, game, item)
            assert item["accepted_frames"] == (151 if region == "pal" else 181)
            assert item["cancel1"] and item["cancel2"]
            if game == "CG":
                assert 0 < item["return_ms"] < 1000


def validate(root, *, mux=False, build_only=False):
    counts = {}

    def read(name):
        file = "result.json" if name.startswith("winter") else "results.json"
        data = json.loads((root / name / file).read_text(encoding="utf-8"))
        assert data.get("crt_sha256", data.get("sha256")) == t.TARGET, name
        counts[name] = len(data.get("results", [data]))
        return data

    def matrix(name, keys, expected, status=True):
        rows = read(name)["results"]
        keys = keys.split()
        actual = {tuple(row[k] for k in keys) for row in rows}
        expected = set(expected)
        assert len(actual) == len(rows) and actual == expected, (name, expected ^ actual)
        for row in rows:
            assert not row.get("error") and not row.get("errors"), (name, row)
            assert not status or row["status"] == "PASS", (name, row)
        return rows

    def events(name, ids=EVENTS):
        return matrix(name, "id", product(ids))

    build = read("build")
    assert build["status"] == "PASS" and all(build["targets"].values())
    assert len(set(build["passed"])) == 18
    counts["build"] = len(build["passed"]) + 1
    if not build_only:
        titles = set(product(t.GAMES, REGIONS))
        text_games = {pair for pair in titles if pair[0] != "CG"}
        matrix("menu_bytes", "region", product(REGIONS))
        for row in matrix("menu_sites", "game region", titles):
            assert len(row["sites"]) == (4 if row["game"] == "CG" else 2)
            assert all(len(v) == 2 and v[1].startswith("20") for v in row["sites"].values())
        matrix("docs", "game region", titles)
        matrix("results", "game region", text_games)
        matrix("guard", "game region first_port", {(*kr, p) for kr in text_games for p in (1, 2)})
        matrix(
            "players",
            "game region scenario",
            {(*kr, s) for kr in titles for s in ("one", "eight", "keyboard")},
        )
        matrix(
            "timed",
            "game region first_port stagger_ms",
            {(*kr, p, d) for kr in titles for p in (1, 2) for d in (0, 85, 180) if d or p == 2},
        )

        for model in ("standard", "mux") if mux else ("standard",):
            standard = model == "standard"
            for item in matrix(
                "view" if standard else "mux",
                "game screen region",
                {(s[0], s[2], r) for s in SCREENS for r in REGIONS},
            ):
                assert item["single"] == item["both"] == item["fresh_exit"] == "PASS"
            for item in matrix(
                "rolling_exit" if standard else "rolling_mux",
                "region mode joysticks first_port",
                product(REGIONS, MODES, (1, 2), (1, 2)),
            ):
                assert item["cancel"] == item["exit"] == "PASS"
            matrix(
                "swim" if standard else "swim_mux",
                "id region mode",
                product((6, 7), REGIONS, MODES),
            )
            for region in REGIONS:
                name = f"{model}-{region}"
                rows = matrix(name, "game", product(t.GAMES))
                check_rounds(rows, model, region)
                counts[name] = sum(row["event_exits"] for row in rows)

        for region in REGIONS:
            assert read("winter" + region)["result"]["status"] == "PASS"
            ports = read("log" + region)["ports"]
            assert set(ports) == {"1", "2"}
            assert all(not p["changed_names"] and p["samples"] == 48 for p in ports.values())
            assert sum(x["sites"] for x in events("live" + region)) == 209
            for mode in MODES:
                for item in events(mode + region, range(1, 32)):
                    assert (
                        item["mode"] == mode
                        and item["cancel_restore"] == item["release_restore"] == "PASS"
                    )
            matrix("cg" + region, "id mode", product(range(32, 38), MODES))
            events("sid" + region, range(32, 38))
            for prefix, ids in (("raster", EVENTS), ("moving", MOVING), ("hold", HELD)):
                for row in events(prefix + region, ids):
                    ticks = [4, 40, 80, 125] if prefix == "hold" else [4]
                    assert [s["tick"] for s in row["samples"]] == ticks
                    assert all(s["extra_wide_lines"] <= 16 for s in row["samples"])
                    assert row["recovered"]["extra_wide_lines"] <= 16

        samples = matrix(
            "compare", "id region phase", product(EVENTS, REGIONS, ("early", "late")), False
        )
        assert all(
            x["common_pixels"] and not x["p1_wide_samples"] and not x["p2_wide_samples"]
            for x in samples
        )
        holds = []
        for row in read("long")["results"]:
            assert row["status"] == "PASS" and row["control_hits"] > 0
            for hold in row["holds"]:
                assert (
                    hold["poll_hits"] > 0
                    and not hold.get("counter_stores", 0)
                    and not hold.get("start", 0)
                )
                holds.append((row["id"], row["region"], hold["port"]))
        assert len(holds) == 148 and set(holds) == set(product(EVENTS, REGIONS, (1, 2)))
        counts["long"] = len(holds)
    scope = "build only" if build_only else "standard and multiplexed" if mux else "standard"
    report = dict(crt_sha256=t.TARGET, scope=scope, counts=counts, status="PASS")
    (root / "summary.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"PASS ({scope}) — {len(counts)} groups. See {root / 'summary.json'}")
    return report
