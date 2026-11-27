"""
Run JavaScript in the game's pages through the dev bridge's page spy and print what each page returned.

    python tools/page_run.py "return document.title"              # every page
    python tools/page_run.py --view view_status_menus file.js     # one view; a file path also works

Needs the dev bridge (dev/bl4ss_dev) running in the game with the UI Link live.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

DEFAULT_GAME = Path.home() / ".local/share/Steam/steamapps/common/Borderlands 4"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("js", help="JavaScript (a function body; use return), or a path to a .js file")
    parser.add_argument("--view", default="*")
    parser.add_argument("--game", type=Path, default=DEFAULT_GAME)
    parser.add_argument("--wait", type=float, default=3.0, help="seconds to collect answers")
    args = parser.parse_args()

    js = Path(args.js).read_text(encoding="utf-8") if Path(args.js).is_file() else args.js
    bridge = args.game / "sdk_mods" / ".bl4ss_dev"
    out = bridge / "page_out.log"
    start = out.stat().st_size if out.exists() else 0
    seq = int(time.time() * 1000)
    tmp = bridge / "page_in.tmp"
    tmp.write_text(json.dumps({"seq": seq, "view": args.view, "js": js}), encoding="utf-8")
    tmp.replace(bridge / "page_in.json")
    time.sleep(args.wait)
    if not out.exists():
        print("No answers: is the page spy running?", file=sys.stderr)
        return 1
    with out.open(encoding="utf-8") as f:
        f.seek(start)
        text = f.read()
    blocks = [b for b in text.split("# seq ") if b.startswith(str(seq))]
    if not blocks:
        print("No page answered in time.", file=sys.stderr)
        return 1
    for block in blocks:
        print("# " + block, end="" if block.endswith("\n") else "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
