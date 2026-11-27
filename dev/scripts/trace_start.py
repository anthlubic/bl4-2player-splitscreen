# Dev bridge script: hook every game function whose name suggests character creation, character select, shared
# progression or saving, and record calls to sdk_mods/.bl4ss_dev/trace.log. Run trace_stop.py to remove the hooks.
# Each function's first calls are logged in full; after that only a running count, so per-frame functions don't
# flood the file.
import sys
import time

from unrealsdk.hooks import Type, add_hook

WORDS = ("character", "progress", "newgame", "new_game", "savegame", "saveslot", "profile", "select", "create",
         "shared", "classpick", "vaulthunter", "frontend", "station", "loadchar", "latejoin")
SKIP = ("tick", "getdebug", "anim", "material", "audio", "sound", "niagara", "physics", "render", "/script/engine.")
MAX_FULL = 4

bridge = sys.modules["bl4ss_dev"].BRIDGE_DIR
trace_path = bridge / "trace.log"
trace_path.write_text("")
bl4ss = sys.modules["bl4ss"]
_trace_counts: dict[str, int] = {}


def _who(obj):
    try:
        for i, pc in enumerate(bl4ss.players.controllers()):
            if obj is pc or getattr(obj, "Owner", None) is pc or getattr(obj, "PlayerController", None) is pc:
                return f"P{i + 1}"
            ps = pc.PlayerState
            if ps is not None and obj is ps:
                return f"P{i + 1}.state"
    except Exception:  # noqa: BLE001
        pass
    return ""


def _make(path):
    def cb(obj, args, _ret, _func):
        n = _trace_counts.get(path, 0) + 1
        _trace_counts[path] = n
        if n > MAX_FULL:
            return
        try:
            detail = repr(args)[:300]
        except Exception as e:  # noqa: BLE001
            detail = f"<{e}>"
        with trace_path.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {_who(obj):8} {path}  obj={obj.Name}  args={detail}\n")
    return cb


hooked = []
for fn in unrealsdk.find_all("Function", False):
    path = fn._path_name()
    low = path.lower()
    if not any(w in low for w in WORDS) or any(s in low for s in SKIP):
        continue
    try:
        add_hook(path, Type.PRE, "bl4ss_trace", _make(path))
        hooked.append(path)
    except Exception:  # noqa: BLE001
        pass
sys.modules["bl4ss_dev"].TRACE_HOOKS = hooked
print(f"tracing {len(hooked)} functions into {trace_path}")
