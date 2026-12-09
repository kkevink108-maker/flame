# Flame / Cube bot — handoff notes for Claude

Everything a new session needs. The user is non-technical: answer plainly, send a zip of the
changed files (or the full `Flame_Bot.zip`) after every change, and give exact click-by-click steps.

## What it is
A MapleStory helper running on the **main PC** (Windows, Python). It watches the reset window
(bonus-stat **flames** and potential **cubes**), reads the "Combat Power Change" numbers and, for
cubes, the 3 potential lines, then either resets again or stops and selects AFTER.
Inputs go to the **game laptop** through a **Raspberry Pi Pico WH** acting as USB keyboard + absolute
mouse, driven over a **CP2102 USB-serial** adapter on the main PC.

```
main PC: OBS (captures laptop) -> bot (pc/) -> CP2102 --UART--> Pico WH --USB HID--> game laptop
wiring: CP2102 TX -> GP5, RX -> GP4, GND -> GND. 115200 baud.
```
The user also offered a one-PC mode (`"setup": "one_pc"` in config.json); not in use.

## Layout
- `pc/` — the bot. Start with `start.bat` (no console, log in `bot.log`) or `start_with_console.bat`.
  - `bot.py` main loop, menu commands, settings (`DEFAULTS`), roll log, results log
  - `detector.py` finds the reset window (template match on "Reset x1/x3" + colour fallback for the
    wide single button, flame vs cube row of numbers, keeps it found while the mouse covers it)
  - `ocr.py` digit reader for the CP numbers (glyph templates in `templates/glyphs`)
  - `lines.py` cube line reader (RapidOCR) + line types + targets; `line_picker.py` the dialog
  - `monitor.py` the live window — **user's own pink design**, backdrop `flame-reference.png` (keep it)
  - `capture.py` sources: window (PrintWindow), region, screen, **OBS Virtual Camera** (`camera_picker.py`)
  - `pico_link.py` serial protocol, glide/click/key; `notify.py` Discord webhook; `launcher.py` menu
- `firmware/` Pico SDK 2.1.1 + TinyUSB source; `prebuilt/flame_hid_pico.uf2` (Pico WH, RP2040),
  `flame_hid_pico2.uf2`. Protocol: `PING`->`PONG`, `MOVE x y` (0..32767), `CLICK`, `KEY name`
  (ENTER, SPACE, ESC, ...) -> `OK` / `ERR ...`. The original firmware was lost and rebuilt from scratch.
- `pc/samples/` real screenshots; `rolls_emblem/` 50 recorded rolls + `truth.txt` (checked by eye).

## Behaviour the user chose (don't change without asking)
- Reset with **Space, Enter, Enter** (toggle "using" -> MOUSE CLICK exists). Mouse is only used to click AFTER.
- Waits: 0.5 s before Space, 0.42 s Space->Enter, 0.28 s Enter->Enter, 0.6 s after; all **±20% random**.
  Pico holds keys 50-80 ms, clicks 40-70 ms; mouse glides on a curved path.
- A roll counts as done when the numbers **or the lines** change (cubes can repeat the same CP).
  Two equal reads 0.2 s apart before acting.
- Stop rules (monitor "Stop when"): **CP GAIN** (on/off) **OR** a **LINES** target. LINES opens a dialog:
  drop/meso counts, or **Pick 3 lines** (ATT, Magic ATT, Boss, IED, Damage, STR/DEX/INT/LUK, All Stats,
  Any stat, HP, Crit Damage, Crit Rate, Cooldown, Drop, Meso, Any) in any or exact order; presets.
  "+ CP GAIN" makes lines count only together with a CP gain.
- Logs: `results.csv` (every hit), `rolls/<time>/` first 50 rolls each start (csv + picture per roll) —
  the user sends these zipped to check accuracy.
- Monitor is a normal window (not always-on-top). No console window.

## Hard-won facts
- **RapidOCR must be `rapidocr-onnxruntime==1.2.3`.** 1.4.x ignores the per-row "no detection" mode
  (3-7 s per roll, numbers cut off) and its model misreads lines (86-171/192). The bot pauses with the
  fix if another version is installed. Lines are read as 3 fixed rows, recognition only, grade icon cut
  off (`ICON_W`), 1.5x upscale: ~35 ms / roll. Verified 192/192 on all recorded rolls at 1.0-2.0x and ±3 px.
- Game wording: "Attack Power +13%", "Magic ATT +13%", "Ignore Defense +40%", "Critical Rate +12%",
  "All Stats +7%", "Item Drop Rate +20%", "Mesos Obtained +20%". Flat "+32" lines are not ATT %.
  The reader drops letters sometimes ("Atack", "All tats", "S8TR"); `line_types()` tolerates those.
- The flame/cube window has one wide "Reset x1" button; cube numbers sit higher than flame numbers.
- OBS stops drawing a covered projector -> window capture freezes. Use the OBS Virtual Camera source.
- Low process priority + fps cap made resets slow; reverted. Keep `bot.py` loop timing as is.
- `config.json` (has the Discord webhook), `results.csv`, `rolls/`, `bot.log`, `debug/` are local only
  (gitignored). Never commit the webhook.

## Testing here (Linux container, no Windows/OBS/Pico)
- `python3.13` has cv2 + rapidocr 1.2.3. Simulate the bot with a fake source and fake Pico
  (see git history for sim scripts: frames switch when `SPACE` is pressed). Dialogs: `xvfb-run` with
  `/usr/bin/python3.12` (has tkinter) + `import -window root` for a screenshot.
- Accuracy check: read `pc/samples/rolls_emblem/roll_*.png` and compare with `truth.txt`.
- Pushes go to branch `claude/ocr-number-detector-pico-j4n702` (main is empty).

## Open items
- OBS Virtual Camera capture is new and untested on the real PC.
- No recorded rolls yet with Boss lines (secondary); ask for 50 rolls if the user cubes one.

## Off-limits (already declined)
Hiding the bot from anti-cheat / disguising files; sexualised art of characters who are minors.
The current backdrop is the user's own and stays as is.
