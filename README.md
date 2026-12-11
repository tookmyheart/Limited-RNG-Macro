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
Cash is read by template-matching the green HUD text against `images/glyphs/`. The templates depend on pixel size, so if your Roblox window is a different size than the one they were made at, cash may show as `?`. In that case, use the app's teach option: type in exactly what your HUD shows (for example `$20.3T`) and it learns your characters.
