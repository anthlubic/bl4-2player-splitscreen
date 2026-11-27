"""Install the dev bridge's UI Link pak before a launch, so the page spy works from the next start (host Python)."""

import ctypes
import sys
from pathlib import Path

if not hasattr(ctypes, "WinDLL"):  # Linux host: uilink binds a few user32 calls at import, unused by sync()
    class _NoDLL:
        def __getattr__(self, _name):
            return self

        def __call__(self, *_args, **_kwargs):
            return 0

    ctypes.WinDLL = lambda *_a, **_k: _NoDLL()  # type: ignore[attr-defined]
    ctypes.WINFUNCTYPE = ctypes.CFUNCTYPE  # type: ignore[attr-defined]

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dev" / "bl4ss_dev"))
import uilink  # noqa: E402

game = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / ".local/share/Steam/steamapps/common/Borderlands 4"
print(uilink.sync(game))
