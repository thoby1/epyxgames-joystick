# Epyx Games Collection – Joystick Patch 1.0

I wanted to play the entire Epyx Games Collection on an emulator without reaching for a keyboard. With this patch, you can choose a game, register players and return to the menu using just a joystick.

The patch covers all 37 events in *Summer Games*, *Summer Games II*, *Winter Games*, *World Games* and *California Games* on the Commodore 64.

<p align="center">
  <img src="docs/player.png" width="48%" alt="Winter Games with Player 1 selected">
  <img src="docs/exit.png" width="48%" alt="Hold to Exit during Caber Toss in World Games">
</p>

## Install

1. Extract the patch ZIP and keep the `source` folder beside `patch.py`.
2. Place your legally obtained copy of `epyxgames_crt.zip` beside `patch.py`. Leave the cartridge ZIP compressed.
3. Open a terminal in that folder. Run `py -3 patch.py` on Windows or `python3 patch.py` on Linux or macOS.
4. Load `epyxgames_joystick.crt` in your C64 emulator or on an EasyFlash cartridge (untested).

The patch uses only the Python 3 standard library. You can also pass the path to the original CRT directly, for example `python3 patch.py epyxgames.crt`. The patch verifies both images and leaves the original intact.

## Controls

Use **port 2** for the menus. If your emulator supports it, map a second button on the same controller to **Fire on port 1**. On a physical C64, I'd expect to need one standard joystick in each port for Exit.

| Screen | Controls |
| --- | --- |
| Menus | **Up / Down** moves the selection. **Fire** confirms. |
| Player names | **Fire** accepts the suggested name. Type to replace it. **Down + Fire** finishes after at least one player. |
| Instructions | **Left** goes back a page. **Right** or **Fire** advances. **Down + Fire** closes the reader. |
| Records, ceremonies and the California Games title screen | **Fire** returns to the game menu. Pressing both buttons together works like a single press. |

### Exit

Hold both Fire buttons for about three seconds. Release both when **LET GO TO EXIT** appears or the border turns green. Release either button early to cancel.

From an event or player registration, Exit returns to the current game's menu. Hold both buttons again there to return to game selection.

## How it works

Without the original source code, I used VICE to find where each game reads input. The patch adds small 6502 routines to the cartridge image to handle joystick controls. For Exit, it switches the multiplexer (MUX) select lines as it reads each port's Fire signal.

## Testing

I don't own a C64, so I tested exclusively in emulators, including VICE in PAL and NTSC modes.

Run `python3 tests/run_all.py --build-only` to check the patch and installer. See the [test guide](tests/README.md) for the full VICE suite.

## Credits

John64 brought the five games together on one EasyFlash cartridge in 2012. Lemming tested that release. The original games are by Epyx and their development teams.

Thanks to the [VICE](https://vice-emu.sourceforge.io/) team and the [Batocera](https://batocera.org/) community.

## Disclaimer

This is an unofficial, non-commercial fan project. It is not affiliated with or endorsed by Epyx or the original cartridge developer.

No game files are included. You must provide your own legally obtained copy of the original cartridge image.

The [MIT license](LICENSE) covers the patch code only. All game titles, trademarks, artwork and original game content belong to their respective rights holders.
