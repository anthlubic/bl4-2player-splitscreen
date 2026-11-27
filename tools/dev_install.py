"""
Point the game at this repo for development: sdk_mods/bl4ss and sdk_mods/bl4ss_dev become links to mod/bl4ss and
dev/bl4ss_dev, so a game restart picks up every edit without rebuilding. A packaged bl4ss.sdkmod already in
sdk_mods is moved to sdk_mods/.disabled/ (two copies of one mod conflict).

    python tools/dev_install.py            # link
    python tools/dev_install.py --remove   # unlink (the packaged copy stays in .disabled/)
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GAME = Path.home() / ".local/share/Steam/steamapps/common/Borderlands 4"
LINKS = {"bl4ss": ROOT / "mod" / "bl4ss", "bl4ss_dev": ROOT / "dev" / "bl4ss_dev"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--game", type=Path, default=DEFAULT_GAME)
    parser.add_argument("--remove", action="store_true")
    args = parser.parse_args()

    mods = args.game / "sdk_mods"
    if not mods.is_dir():
        print(f"{mods} not found: install the Oak2 Mod Manager first.")
        return 2
    for name, target in LINKS.items():
        link = mods / name
        if link.is_symlink():
            link.unlink()
        elif link.exists():
            print(f"{link} exists and isn't a link; leaving it alone.")
            continue
        if not args.remove:
            link.symlink_to(target, target_is_directory=True)
            print(f"linked {link} -> {target}")
        else:
            print(f"removed {link}")
    packaged = mods / "bl4ss.sdkmod"
    if not args.remove and packaged.exists():
        disabled = mods / ".disabled"
        disabled.mkdir(exist_ok=True)
        shutil.move(packaged, disabled / packaged.name)
        print(f"moved {packaged.name} to {disabled}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
