import vice as t

"""Read-only tournament driver shared by the functional tests.

The driver chooses controller directions using observed native state. It never
changes that state, forces the CPU, or presses both Fire inputs simultaneously
during natural play.
"""


def register_players(m, key, g, players=1):
    check = t.check
    hook, confirm = g["hook"], g["confirm"]
    check(1 <= players <= 8, "Unsupported test player count")
    t.ready_name(m, key, g, 0)
    for index in range(players):
        addr = t.name_address(m, key)
        m.joy(t.FIRE)
        m.goto(hook, repeat=True)
        m.clear()
        m.goto(confirm)
        check(
            m.read(addr, addr + 7) == f"PLAYER {index + 1}".encode(),
            f"Wrong accepted name for player {index + 1}",
        )
        if key == "CG":
            check(m.byte(0x24) == 8, "Wrong accepted name length")
        else:
            check(m.read(0x0428, 0x044F) == bytes([0x5E]) * 40, "Flag stripe not restored")
            check(
                m.byte({"SG1": 0x3339, "SG2": 0x3A93, "WG": 0x3A93, "WOG": 0x3AD3}[key]) == 0x40,
                "Character raster split not restored",
            )
        t.confirm_flag(m, key, g)
        if index < 7:
            t.ready_name(m, key, g, index + 1)
        addr_count = 0x10 if key == "CG" else 0x081E
        check(
            m.byte(addr_count) == index + 1,
            f"Native registered count incorrect for player {index + 1}",
        )
    if players < 8:
        m.joy(t.DOWN | t.FIRE)
        m.goto(hook, repeat=True)
        m.clear()
        m.goto(confirm)
        check(t.name_length(m, key) == 0, "Finish committed an extra player")
    m.goto(g["loop"])
    t.choose(m, key, g, 0)
    check(m.byte(0x081D if key == "CG" else 0x081E) == players, "Final native count incorrect")
