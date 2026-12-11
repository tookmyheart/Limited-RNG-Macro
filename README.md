# Rebirth Macro (Limited RNG)

A Windows macro for the Roblox game Limited RNG. It handles rebirths, potions, or both. It finds buttons by matching screenshots, and it reads your cash from the top-left HUD so it only rebirths when you can afford the next x10.

## Modes
- **Rebirth**: Progress → x10 → Rebirth → Confirm → Upgrades → Buy Everything → Sure? → repeat. It can wait until your cash reaches a target first.
- **Potions**: watches Merlin's shop and buys and drinks the potions you turn on.
- **Both**: watches the shop. When cash reaches your target, it rebirths x10 until it can't afford another, then reopens the shop.

It works with one full-screen Roblox window (`images/fullscreen/`) or two windows side by side (`images/`).

## Setup
```
pip install -r requirements.txt
python rebirth_macro.py      # classic window
python glass_ui.py           # glass web UI
```

Your settings, including a Discord webhook if you add one, are saved to `settings.json` next to the script. That file is git-ignored, so it stays private.

## Cash reading
Cash is read by matching the green HUD text against the character pictures in `images/glyphs/`. You don't need to set anything up:

- **Any window size.** Each read is also tried at the sizes the characters were saved at (side-by-side and fullscreen). Small windows and fullscreen read with the same files.
- **Teaches itself.** If a character doesn't match, for example at an unusual window size or a new suffix like `Qa`, the reader works it out from the rest of the line (the game always shows 3 digits and then a suffix) and from the last cash it read. It only uses and saves a guess after seeing the same thing 3 times in a row, and it never saves a character that looks like a different one. Learned characters go to `images/glyphs_auto/`; delete that folder to reset them.
- **Teach box (optional).** If a window still shows `?`, type exactly what the HUD shows (for example `$20.3T`) and click Teach.

Keep the Roblox windows visible while the macro runs (not minimized or covered by another window), because it reads the cash from the screen.
