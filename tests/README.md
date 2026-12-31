# Regression tests

Run these commands from the repository root with the original `epyxgames_crt.zip` beside `patch.py`. Use `--original PATH` for a ZIP or CRT elsewhere. Run Python with assertions enabled.

## Build and installer

```sh
python3 tests/run_all.py --build-only
```

This uses only the Python standard library. It checks the cartridge layout, 6502 branch and jump targets, output digest, ZIP handling and overwrite protection.

## Standard VICE

Use standalone VICE with the binary monitor and SDL dummy video driver. The suite was developed with Python 3.12 and x64sc 3.11 on Linux.

```sh
python3 -m pip install -r tests/requirements.txt
python3 tests/run_all.py
```

If x64sc is outside your PATH, add `--vice /path/to/x64sc`. The standard run includes the build checks and exercises all 37 events on PAL and NTSC.

- **Menus** cover joystick navigation, player names, keyboard editing, instructions, records, ceremonies and competition results.
- **Controls** cover both Fire buttons, early release, staggered presses, one and two joysticks, and repeated returns to the game and collection menus.
- **Display** checks the Exit prompt, sprite and register restoration, and background changes against three native frames. The comparison flags more than 16 additional rows with over 160 changed pixels outside the panel, or anywhere after cancellation.
- **Endurance** runs 100 rounds per game and video standard. Each round cancels twice, exits the event and checks the menu. Every tenth round returns to game selection.
- **California Games** checks menu reload time, screen blanking and SID register activity. Audio quality and physical hardware require separate checks.

## Full run with multiplexed input

```sh
python3 tests/run_all.py --vice /path/to/x64sc --mux-vice /path/to/x64sc-mux
```

This adds 32 rounds per game and video standard plus focused tests for swimming, Log Rolling and information screens. It verifies the actual Fire readings from both emulator builds.

For the diagnostic executable, use a separate VICE 3.11 source tree. In `src/c64/c64cia1.c`, insert the following directly after `byte &= read_joyport_dig(JOYPORT_1);` and build x64sc under a separate name.

```c
if ((cia_context->old_pa & 0xc0) != 0x40 ||
    cia_context->c_cia[CIA_DDRA] != 0xc0 ||
    cia_context->c_cia[CIA_DDRB] != 0) {
    byte |= 0x10;
}
```

This simulates port 1 Fire becoming visible only during a multiplexed read. Testing the actual Batocera controller mapping still requires Batocera.

## Results

Every run creates a fresh, ignored folder under `test-runs/`. Use `--report PATH` to choose a new directory. Keep the generated CRT, logs and screenshots local. The runner exits with a nonzero status on failure and writes `summary.json` only after checking coverage.

Each `test_*.py` script also accepts `--help` for targeted checks.
