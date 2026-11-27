"""
Run Python inside the running game through the dev bridge (dev/bl4ss_dev) and print what it printed.

    python tools/dev_run.py snippet.py
    echo 'print(len(unrealsdk.find_all("LocalPlayer", False)))' | python tools/dev_run.py -

The game folder is found from the Steam library; pass --game to override.
"""

from __future__ import annotations

import argparse
import sys
import time
import uuid
from pathlib import Path

DEFAULT_GAME = Path.home() / ".local/share/Steam/steamapps/common/Borderlands 4"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("script", help="a .py file, or - for stdin")
    parser.add_argument("--game", type=Path, default=DEFAULT_GAME)
    parser.add_argument("--timeout", type=float, default=10.0)
    args = parser.parse_args()

    source = sys.stdin.read() if args.script == "-" else Path(args.script).read_text(encoding="utf-8")
    bridge = args.game / "sdk_mods" / ".bl4ss_dev"
    if not bridge.is_dir():
        print(f"No bridge folder at {bridge}: is the dev bridge installed and the game running?", file=sys.stderr)
        return 2
    run_id = uuid.uuid4().hex
    tmp = bridge / "in.tmp"
    tmp.write_text(f"# id: {run_id}\n{source}", encoding="utf-8")
    tmp.replace(bridge / "in.py")

    out = bridge / "out.txt"
    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        try:
            text = out.read_text(encoding="utf-8")
        except OSError:
            text = ""
        if text.startswith(f"# id: {run_id}\n"):
            print(text.split("\n", 1)[1], end="")
            return 0
        time.sleep(0.1)
    print("No answer from the game. It may be loading, or the per-frame tick isn't running:"
          " type `devrun` in the game console to run it by hand.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
