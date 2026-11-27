"""
BL4SS Dev Bridge: runs a Python file inside the running game, for development only. Never shipped.

Drop a script at sdk_mods/.bl4ss_dev/in.py. Within a quarter second the bridge runs it on the game thread and
writes everything it printed (or its traceback) to sdk_mods/.bl4ss_dev/out.txt, then deletes in.py. The first line
of in.py may be `# id: <text>`; out.txt starts with the same id so the caller knows the answer is fresh.

The console command `devrun` runs in.py by hand when the per-frame tick isn't firing (for example before a camera
exists). tools/dev_run.py is the caller on the host side.

Page spy: through the BL4 UI Link (uilink/, from bl4-fix), ui/spy.js runs in every game page. It records what the
page asks the game (engine.call and its answer), tells it (engine.trigger) and listens for (engine.on) into
.bl4ss_dev/page_spy.log. Writing {"seq": n, "view": "<view or *>", "js": "..."} to .bl4ss_dev/page_in.json runs that
JavaScript once in matching pages; answers go to .bl4ss_dev/page_out.log (tools/page_run.py is the caller). The UI
Link talks to its pages over a local HTTP server on 127.0.0.1 with a random port and token.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sys
import time
import traceback
from pathlib import Path

import unrealsdk
from mods_base import SETTINGS_DIR, build_mod, command
from unrealsdk import logging

from . import firston, frametick, uilink

__version__ = "0.1.0"

BRIDGE_DIR = Path(SETTINGS_DIR).parent / ".bl4ss_dev"
IN_FILE = BRIDGE_DIR / "in.py"
OUT_FILE = BRIDGE_DIR / "out.txt"
PAGE_IN = BRIDGE_DIR / "page_in.json"
PAGE_SPY_LOG = BRIDGE_DIR / "page_spy.log"
PAGE_OUT_LOG = BRIDGE_DIR / "page_out.log"
SPY_KEY = "bl4ss_spy"
SPY_UI_DIR = "OakGame/Content/uiresources/bl4ss_dev"
SPY_URL = "coui://uiresources/bl4ss_dev/spy.js"

# Kept between runs so a script can stash objects for the next one.
_namespace: dict[str, object] = {"unrealsdk": unrealsdk, "sys": sys, "time": time}


def _run_pending() -> None:
    if not IN_FILE.exists():
        return
    try:
        source = IN_FILE.read_text(encoding="utf-8")
    except OSError:
        return  # still being written; next tick
    IN_FILE.unlink(missing_ok=True)
    first = source.split("\n", 1)[0]
    run_id = first[len("# id:"):].strip() if first.startswith("# id:") else ""
    buffer = io.StringIO()
    started = time.perf_counter()
    with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
        try:
            exec(compile(source, str(IN_FILE), "exec"), _namespace)  # noqa: S102 - dev tool, local file only
        except BaseException:  # noqa: BLE001 - report everything, never break the game thread
            traceback.print_exc()
    elapsed_ms = (time.perf_counter() - started) * 1000
    body = f"# id: {run_id}\n# ran in {elapsed_ms:.1f} ms\n{buffer.getvalue()}"
    tmp = OUT_FILE.with_suffix(".tmp")
    tmp.write_text(body, encoding="utf-8")
    os.replace(tmp, OUT_FILE)


@frametick.tick("bl4ss_dev_bridge", every=0.25)
def _poll() -> None:
    _run_pending()


@frametick.tick("bl4ss_dev_uilink")
def _link_tick() -> None:
    uilink.tick()


_page_request: dict[str, object] = {"seq": 0, "view": "", "js": ""}
_page_request_stamp = 0


def _spy_state() -> dict[str, object]:
    """The page REPL's current request, re-read when page_in.json changes."""
    global _page_request, _page_request_stamp
    try:
        stamp = PAGE_IN.stat().st_mtime_ns
    except OSError:
        return _page_request
    if stamp != _page_request_stamp:
        _page_request_stamp = stamp
        try:
            _page_request = json.loads(PAGE_IN.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        uilink.changed(SPY_KEY)
    return _page_request


def _spy_act(action: dict[str, object]) -> None:
    kind = action.get("kind")
    view = action.get("view", "")
    if kind == "log":
        with PAGE_SPY_LOG.open("a", encoding="utf-8") as f:
            for line in action.get("lines", []):  # type: ignore[union-attr]
                stamp = time.strftime("%H:%M:%S", time.localtime(line.get("t", 0) / 1000))
                f.write(f"{stamp} {view:28} {line.get('kind', ''):8} {line.get('name', '')}({line.get('args', '')})"
                        f"{' ' + line['extra'] if line.get('extra') else ''}\n")
    elif kind == "result":
        with PAGE_OUT_LOG.open("a", encoding="utf-8") as f:
            f.write(f"# seq {action.get('seq')} view {view}\n{action.get('out')}\n")


def _publish_spy() -> None:
    game_dir = uilink.GAME_DIR
    if game_dir is None:
        return
    target = game_dir / SPY_UI_DIR
    target.mkdir(parents=True, exist_ok=True)
    data = (Path(__file__).parent / "ui" / "spy.js").read_bytes()
    path = target / "spy.js"
    if not (path.is_file() and path.read_bytes() == data):
        path.write_bytes(data)


@command("devrun", description="Run sdk_mods/.bl4ss_dev/in.py now (dev bridge).")
def _devrun(_args: argparse.Namespace) -> None:
    _run_pending()
    logging.info("[BL4SS Dev] devrun finished")


def _on_enable() -> None:
    BRIDGE_DIR.mkdir(parents=True, exist_ok=True)
    logging.info(f"[BL4SS Dev] bridge watching {IN_FILE}")
    try:
        _publish_spy()
        uilink.register(SPY_KEY, SPY_URL, _spy_state, _spy_act, views=(uilink.ANY,), mod="BL4SS Dev Bridge")
        logging.info(f"[BL4SS Dev] page spy registered; UI Link status: {uilink.status()}")
    except Exception as e:  # noqa: BLE001
        logging.error(f"[BL4SS Dev] page spy failed to start: {type(e).__name__}: {e}")


def _on_disable() -> None:
    uilink.unregister(SPY_KEY)


firston.ensure_on(__name__)
mod = build_mod(hooks=[_poll, _link_tick], commands=[_devrun], on_enable=_on_enable, on_disable=_on_disable)
