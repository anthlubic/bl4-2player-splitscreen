# Dev bridge script: like trace_start.py, but hooks every menu-script function and every player controller / local
# player / player state function (minus per-frame getters), to catch what a menu button actually calls.
import sys
import time

from unrealsdk.hooks import Type, add_hook

PREFIXES = ("/game/ui/", "/script/oakgame.oakuiscript", "/script/gbxui", "/script/oakgame.oakplayercontroller:",
            "/script/gbxgame.gbxplayercontroller:", "/script/oakgame.oaklocalplayer:", "/script/oakgame.oakplayerstate:",
            "/script/oakgame.oakgameinstance:", "/script/gbxgame.gbxgameinstance:")
SKIP_WORDS = ("tick", "getdebug", "indicator", "datacollector", "tooltip", "hover", "anim")
MAX_FULL = 6

bridge = sys.modules["bl4ss_dev"].BRIDGE_DIR
trace_path = bridge / "trace_ui.log"
trace_path.write_text("")
bl4ss = sys.modules["bl4ss"]
_trace_counts: dict[str, int] = {}


def _who(obj):
    try:
        for i, pc in enumerate(bl4ss.players.controllers()):
            if obj is pc or obj is pc.Player or obj is pc.PlayerState:
                return f"P{i + 1}"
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
            f.write(f"{time.strftime('%H:%M:%S')} {_who(obj):3} {path}  obj={obj.Name}  args={detail}\n")
    return cb


hooked = []
for fn in unrealsdk.find_all("Function", False):
    path = fn._path_name()
    low = path.lower()
    if not low.startswith(PREFIXES) or any(s in low for s in SKIP_WORDS):
        continue
    # plain getters fire constantly and change nothing
    name = low.rsplit(":", 1)[-1]
    if name.startswith(("get", "is", "has", "can", "should")):
        continue
    try:
        add_hook(path, Type.PRE, "bl4ss_trace", _make(path))
        hooked.append(path)
    except Exception:  # noqa: BLE001
        pass
sys.modules["bl4ss_dev"].TRACE_HOOKS = hooked
print(f"tracing {len(hooked)} functions into {trace_path}")
