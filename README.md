# Rebirth Macro (Limited RNG)

A Windows macro for the Roblox game Limited RNG. It handles rebirths, potions, or both. It finds buttons by matching screenshots, and it reads your cash from the top-left HUD so it only rebirths when you can afford the next x10.

## Modes
- **Rebirth**: Progress → x10 → Rebirth → Confirm → Upgrades → Buy Everything → Sure? → repeat. It can wait until your cash reaches a target first.
- **Potions**: watches Merlin's shop and buys and drinks the potions you turn on.
- **Both**: watches the shop. When cash reaches your target, it rebirths x10 until it can't afford another, then reopens the shop.

It works with one full-screen Roblox window (`images/fullscreen/`), two side by side (`images/`) or three side by side (`images/three/`; until you capture pictures for it, it uses the two-side-by-side ones).

**Arrange windows** (Home page): shows every open Roblox client with a preview and its cash, so you can tell them apart. Click 1-3 in order (1 goes on the left) and it lays them out on your main monitor: one fills the screen, two or three share it in equal columns. The layout switches to match. Only Roblox windows you can actually see are used. One that's covered, minimized or on another monitor is ignored.

## Setup
Double-click **`Start Macro.bat`**.

- **First time:** it finds Python 3.11-3.13 (or installs Python 3.12 for your user with winget), makes its own `.venv` folder, installs everything in `requirements.txt`, then opens the macro. This takes a few minutes.
- **After that:** it opens the macro straight away. It only reinstalls if `requirements.txt` changes.
- **Auto-update:** every time you start it, it checks GitHub for a newer version and installs it before opening (skipped if you're offline). Your `settings.json`, debug recordings and any button picture or cash character you captured yourself are never overwritten. A copy that's a git checkout isn't auto-updated (use `git pull`).
- If the macro fails to open, the error is shown in a popup and saved to `error.log`.

Everything is in the one window: capture and test button pictures on the **Rebirth** and **Potions** pages, and the cash reader and teach box on **Settings**. **F9** starts and **F8** stops, even while you're in the game.

Manual setup instead: `pip install -r requirements.txt`, then `python glass_ui.py`.

Your settings, including a Discord webhook if you add one, are saved to `settings.json` next to the script. That file is git-ignored, so it stays private.

## Cash reading
Cash is read by matching the green HUD text against the character pictures in `images/glyphs/`. You don't need to set anything up:

- **Any window size.** Each read is also tried at the sizes the characters were saved at (side-by-side and fullscreen). Small windows and fullscreen read with the same files.
- **Teaches itself.** If a character doesn't match, for example at an unusual window size or a new suffix like `Qa`, the reader works it out from the rest of the line (the game always shows 3 digits and then a suffix) and from the last cash it read. It only uses and saves a guess after seeing the same thing 3 times in a row, and it never saves a character that looks like a different one. Learned characters go to `images/glyphs_auto/`; delete that folder to reset them.
- **Teach box (optional).** If a window still shows `?`, type exactly what the HUD shows (for example `$20.3T`) and click Teach (Settings → Cash reader).

Keep the Roblox windows visible while the macro runs (not minimized or covered by another window), because it reads the cash from the screen.
