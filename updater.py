"""Auto-update: Start Macro.bat runs this before opening the macro.

Asks GitHub for the newest commit on main. If it's newer than what's installed, downloads it and
updates the files - but never touches what's yours:
  * settings.json, debug/, .venv/, images/glyphs_auto/ ... aren't part of the download at all;
  * a picture you captured (or a cash character you taught) is kept: any file under images/ that
    differs from the version that was installed stays as you made it.
Your own copy of a git checkout (a .git folder) is never updated - use git there.

Exit code 10 = files were updated (the .bat restarts itself, in case it was updated too).
Anything going wrong (offline, GitHub down) just skips the update.
"""
import hashlib
import io
import json
import os
import sys
import time
import urllib.request
import zipfile

REPO = "tookmyheart/Limited-RNG-Macro"
BRANCH = "main"
HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "update_state.json")
UA = {"User-Agent": "rebirth-macro-updater"}
NEVER = ("settings.json", "update_state.json", "error.log")          # never written by an update
NEVER_DIRS = (".venv/", "debug/", ".git/", "images/glyphs_auto/")


def sha1(data):
    return hashlib.sha1(data).hexdigest()


def get(url, timeout, headers=None):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_file(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".updating"
    with open(tmp, "wb") as f:
        f.write(data)
    try:
        os.replace(tmp, path)
    except PermissionError:              # e.g. the .bat that's running right now: write it in place
        with open(path, "wb") as f:
            f.write(data)
        os.remove(tmp)


def main():
    if os.path.isdir(os.path.join(HERE, ".git")):
        return 0                                         # a developer's git checkout: leave it to git
    state = load_state()
    try:
        latest = get(f"https://api.github.com/repos/{REPO}/commits/{BRANCH}", 6,
                     {"Accept": "application/vnd.github.sha"}).decode().strip()
    except Exception as e:  # noqa - offline etc.
        print(f"Couldn't check for updates ({e.__class__.__name__}) - opening the version you have.")
        return 0
    if len(latest) != 40 or latest == state.get("sha"):
        return 0

    print(f"Updating the macro to the newest version ({latest[:7]})...")
    try:
        z = zipfile.ZipFile(io.BytesIO(get(f"https://codeload.github.com/{REPO}/zip/{latest}", 60)))
    except Exception as e:  # noqa
        print(f"Couldn't download the update ({e.__class__.__name__}) - opening the version you have.")
        return 0

    new = {}
    for info in z.infolist():
        if info.is_dir():
            continue
        rel = info.filename.split("/", 1)[1] if "/" in info.filename else ""
        if not rel or rel in NEVER or rel.startswith(NEVER_DIRS) or ".." in rel.split("/"):
            continue
        data = z.read(info)
        if rel.lower().endswith(".bat"):                 # cmd needs CRLF line endings
            data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        new[rel] = data

    installed = state.get("files", {})                   # what the last update put there
    changed, kept, removed = [], [], []
    for rel, data in new.items():
        dst = os.path.join(HERE, *rel.split("/"))
        h = sha1(data)
        if os.path.exists(dst):
            with open(dst, "rb") as f:
                mine = sha1(f.read())
            if mine == h:
                continue
            # yours if you changed it since it was installed - or, with no record yet, if it's a picture
            yours = mine != installed[rel] if rel in installed else rel.startswith("images/")
            if yours:
                kept.append(rel)
                continue
        write_file(dst, data)
        changed.append(rel)
    for rel, h in installed.items():                    # removed upstream: delete only if untouched
        dst = os.path.join(HERE, *rel.split("/"))
        if rel not in new and os.path.exists(dst):
            with open(dst, "rb") as f:
                if sha1(f.read()) == h:
                    os.remove(dst)
                    removed.append(rel)

    with open(STATE, "w", encoding="utf-8") as f:
        json.dump({"sha": latest, "time": time.time(), "files": {r: sha1(d) for r, d in new.items()},
                   "note": {"changed": len(changed) + len(removed), "kept": kept}}, f, indent=1)
    print(f"Updated {len(changed)} file(s), removed {len(removed)}, kept {len(kept)} of your own.")
    return 10 if changed or removed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as e:  # noqa - an update must never stop the macro from opening
        print(f"Update skipped: {e!r}")
        sys.exit(0)
