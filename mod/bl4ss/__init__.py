"""
BL4 2-Player Split-Screen Unlocked: two-player local split-screen for Borderlands 4 on PC.

The game already ships couch co-op; on PC it never finishes setting up the second local player. This mod:
- adds Player 2 on the main menu as soon as a second controller is connected (checked every second), or with F9 or
  the button in the mods menu, and says on screen what it did or why it couldn't;
- lets the game's login check answer for Player 2 (see native.py), so a new Player 2 character can be created,
  loads into the world and is saved in Player 2's own folder;
- gets Player 2's Shared Progression choice accepted (the game holds it until Player 2 counts as the signed-in
  player): right after Player 2 clicks on the new-game screen, Player 2 is the signed-in player for a moment;
- gives P2 the same DLC entitlements as P1, so DLC Vault Hunters aren't padlocked for P2 (see entitlements.py);
- marks P2 "client ready" when it travels, so it actually arrives in the world (see native.py);
- keeps one player's menu from dropping the other half to 10% render resolution (see render.py);
- keeps P1's mouse look while P2's menu is open, and makes P2's controller cursor visible in menus.
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from mods_base import BoolOption, ButtonOption, build_mod, command, hook
from unrealsdk import logging
from unrealsdk.hooks import Type

from . import entitlements, firston, frametick, native, notice, players, render

if TYPE_CHECKING:
    from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

__version__ = "0.10.0"
__author__ = "TitanNav, Whitepaw Studios"

LOG_PREFIX = "[BL4SS]"
UI_SCRIPT = "/Game/UI/Scripts/ui_script_menu_base.ui_script_menu_base_C"
TITLE_MENU = "def_title_menu_oak"
NEW_GAME_MENU = "def_menu_new_game"
P2_KEY = "F9"  # F7 is the BL4 Mod Menu's key
LEAVE_BUTTON = "Gamepad_Special_Left"  # Share on PlayStation pads, View on Xbox pads
LEAVE_HOLD_S = 2.0
LEAVE_NAME = "Share / View"
AUTO_JOIN_EVERY_S = 1.0
SHARED_PROGRESSION_HOLD_S = 0.35  # how long Player 2 is the signed-in player after a new-game screen click

auto_join = BoolOption(
    "Auto-join Player 2",
    True,
    description="Add Player 2 on the main menu whenever a second controller is connected.",
)
shared_progression_assist = BoolOption(
    "Shared Progression assist",
    True,
    description=(
        "When Player 2 creates a character, the game only accepts the Shared Progression choice from the signed-in"
        " player. With this on, Player 2 counts as the signed-in player for a moment after each click on that screen."
    ),
)

_p2_dismissed = False  # P2 was removed by hotkey or Leave Split Screen; don't auto re-add this session
_had_p2 = False
_swapped = False


def _quoted_name(value: object) -> str:
    """First quoted name in a GbxDefPtr / GameDataHandle repr, e.g. FGameDataHandle(24576, 'World_P.X', None)."""
    text = repr(value)
    return text.split("'")[1] if "'" in text else ""


def _widget_name(args: WrappedStruct) -> str:
    return _quoted_name(args.OwningWidgetDef)


def _same(a: UObject | None, b: UObject | None) -> bool:
    return a is not None and b is not None and a._get_address() == b._get_address()


def _swap_out(reason: str) -> None:
    """Give each player its own platform user back, if a creation swap is in effect."""
    global _swapped
    if _swapped:
        if len(players.controllers()) >= 2:
            players.set_platform_users(0, 1)
        _swapped = False
        logging.info(f"{LOG_PREFIX} control swap ended ({reason})")


def _try_auto_join(reason: str) -> None:
    global _had_p2, _p2_dismissed
    count = len(players.controllers())
    if count >= 2:
        _had_p2 = True
        return
    _swap_out("Player 2 gone")
    entitlements.reset()
    if _had_p2:
        # P2 existed earlier this session and is gone now: the players chose Leave Split Screen.
        _p2_dismissed = True
        _had_p2 = False
    if count == 1 and auto_join.value and not _p2_dismissed and players.second_gamepad_connected():
        logging.info(f"{LOG_PREFIX} auto-join ({reason})")
        if players.add_p2():
            _had_p2 = True
            entitlements.share_with_p2()
            notice.show("Player 2 joined", [f"Player 2 leaves: hold {LEAVE_NAME} on their controller, or press {P2_KEY}"])
        else:
            _p2_dismissed = True  # don't retry (and re-report) every second; F9 tries again
            notice.show("Player 2 couldn't join", [f"Press {P2_KEY} on the main menu to try again"], error=True)


@hook("/Script/OakGame.OakPlayerController:ClientNotifyTeleporting", Type.POST)
def on_travel_notice(obj: UObject, args: WrappedStruct, _ret: Any, _func: BoundFunction) -> None:
    try:
        # The creation swap ends on the first notice that names a station: picking the class moves the player to a
        # front-end station ('Intro_P.Intro_P_mainmenu'), so control returns by itself once creation is done — and a
        # swap is never carried into the world. Completion notices (station 'None') are ignored.
        station = _quoted_name(args.station)
        if station not in ("", "None"):
            _swap_out(f"travel to {station}")
            _end_wake(f"cut short by travel to {station}")
        index = players.index_of(obj)
        if index is None:
            return
        if index >= 1 and native.is_ready(obj._get_address()) is False:
            ok = native.mark_ready(obj._get_address())
            logging.info(f"{LOG_PREFIX} Player {index + 1} marked ready for arrival ({'ok' if ok else 'FAILED'})")
        render.lock_render_scale()
    except Exception as e:  # noqa: BLE001 - a hook must never break the game's travel
        logging.error(f"{LOG_PREFIX} travel hook: {type(e).__name__}: {e}")


@hook("/Script/GbxGame.GbxPlayerController:ServerRefreshPlayerEntitlementFacts", Type.PRE)
def on_entitlement_refresh(obj: UObject, args: WrappedStruct, _ret: Any, _func: BoundFunction) -> None:
    try:
        entitlements.on_refresh(obj, args)
    except Exception as e:  # noqa: BLE001
        logging.error(f"{LOG_PREFIX} entitlement hook: {type(e).__name__}: {e}")


@hook(f"{UI_SCRIPT}:MenuOpen", Type.POST)
def on_menu_open(_obj: UObject, args: WrappedStruct, _ret: Any, _func: BoundFunction) -> None:
    try:
        pcs = players.controllers()
        if len(pcs) >= 2:
            entitlements.share_with_p2()  # before every menu: the game refreshes P2's own entitlements as it goes
        if pcs and _widget_name(args) == TITLE_MENU and _same(args.WorldContextObject, pcs[0]):
            _try_auto_join("title menu opened")
        elif len(pcs) >= 2 and pcs[0].Pawn is not None and not _same(args.WorldContextObject, pcs[0]):
            if _same(args.WorldContextObject, pcs[1]):
                _wake_p2_cursor()
            _keep_p1_mouse_look()
    except Exception as e:  # noqa: BLE001
        logging.error(f"{LOG_PREFIX} menu-open hook: {type(e).__name__}: {e}")


def _menu_owner(args: WrappedStruct) -> int | None:
    for i, pc in enumerate(players.controllers()):
        if _same(args.WorldContextObject, pc):
            return i
    return None


# Shared Progression assist. Player 2's new-game screen sends its choice to the game, which holds it until Player 2
# is the signed-in (primary) platform user. Making Player 2 primary for a moment releases it; the engine moves
# Player 1 to Player 2's user meanwhile, and both are put back right after. Only on the main menu, only for clicks
# on Player 2's new-game screen, never during the class pick (keeping the users swapped through the class pick
# broke the new character).
_sp_restore_at = 0.0


def _sp_restore() -> None:
    global _sp_restore_at
    _sp_restore_at = 0.0
    if len(players.controllers()) >= 2 and players.platform_users()[:2] != (0, 1):
        players.set_platform_users(0, 1)


@hook(f"{UI_SCRIPT}:ElementClicked", Type.POST)
def on_element_clicked(_obj: UObject, args: WrappedStruct, _ret: Any, _func: BoundFunction) -> None:
    global _sp_restore_at
    try:
        if not shared_progression_assist.value or _sp_restore_at or not players.on_main_menu():
            return
        if _widget_name(args) != NEW_GAME_MENU or _menu_owner(args) != 1:
            return
        players.set_platform_users(1, 0)
        _sp_restore_at = time.monotonic() + SHARED_PROGRESSION_HOLD_S
    except Exception as e:  # noqa: BLE001
        logging.error(f"{LOG_PREFIX} shared progression assist: {type(e).__name__}: {e}")
        _sp_restore()


@hook("/Script/OakGame.OakPlayerController:ServerNotifyCharacterSelectFinished", Type.POST)
def on_character_selected(obj: UObject, args: WrappedStruct, _ret: Any, _func: BoundFunction) -> None:
    try:
        if players.index_of(obj) != 1 or not args.bSelected or not players.on_main_menu():
            return
        _sp_restore()  # never carry a swap past the class pick
        notice.show("Player 2's Vault Hunter is ready", [
            "Player 2: press Circle / B to leave the class screen",
            "Player 1: press Continue when you're both ready",
        ])
    except Exception as e:  # noqa: BLE001
        logging.error(f"{LOG_PREFIX} character select hook: {type(e).__name__}: {e}")


# Actions a few frames after a menu opens, driven by a HUD widget tick (two tick per frame).
_scheduled: list[tuple[int, str, Callable[[], None]]] = []  # (ticks left, label, action)


def _schedule(ticks: int, label: str, action: Callable[[], None]) -> None:
    _scheduled.append((ticks, label, action))


@hook("/Script/GbxUIUMG.GbxUIUMGTickWidget:BP_TickWidget", Type.POST)
def on_widget_tick(_obj: UObject, _args: WrappedStruct, _ret: Any, _func: BoundFunction) -> None:
    if not _scheduled:
        return
    due = [(label, action) for ticks, label, action in _scheduled if ticks <= 1]
    _scheduled[:] = [(ticks - 1, label, action) for ticks, label, action in _scheduled if ticks > 1]
    for label, action in due:
        try:
            action()
        except Exception as e:  # noqa: BLE001
            logging.error(f"{LOG_PREFIX} {label}: {type(e).__name__}: {e}")


# In the world, another player's menu switches the one shared game viewport into a UI input mode, where the mouse is
# only captured while a button is held: P1's next click releases it and P1 loses mouse look (holding aim keeps it).
# Re-applying P1's game-only input mode restores permanent capture; P2's menu keeps working with its controller.
# Done when the menu opens and again a few frames later, in case the menu applies its mode late.
MOUSE_LOOK_RETRY_TICKS = 40
_mouse_look_logged = False


def _keep_p1_mouse_look() -> None:
    global _mouse_look_logged
    if players.keep_mouse_look(0):
        _schedule(MOUSE_LOOK_RETRY_TICKS, "mouse-look retry", lambda: players.keep_mouse_look(0))
        if not _mouse_look_logged:
            _mouse_look_logged = True
            logging.info(f"{LOG_PREFIX} Player 2 menu opened: keeping Player 1's mouse look")


# P2's controller cursor in menus stays invisible (the menu still follows it) until P2's menu has received real mouse
# movement while P2 owned the mouse. On P2's first menu in the world: swap platform users (P2 gets the mouse) and
# nudge the OS mouse; on the first widget tick of a later frame (the nudge has been read by then) nudge it back, swap
# back and re-apply P1's mouse look. The swap lasts one frame — the menu-open frame. Once per Player 2.
# While P1's own menu is open the mouse isn't captured and the nudge goes to whatever is under the pointer, so for that
# frame the pointer is parked over P2's half and then put back.
WAKE_STALL_SECONDS = 1.0  # the wake takes one frame; longer means the widget ticks stopped
_woken: set[int] = set()  # Player 2 local-player addresses whose cursor was woken
_waking = False
_wake_started = 0.0
_wake_frame = 0
_wake_pointer: tuple[int, int] | None = None  # where to put the pointer back


def _wake_p2_cursor() -> None:
    global _waking, _wake_started, _wake_frame, _wake_pointer
    lps, pcs = players.local_players(), players.controllers()
    if _waking or _swapped or len(lps) < 2 or len(pcs) < 2 or lps[1]._get_address() in _woken:
        return
    _wake_pointer = None
    if pcs[0].bShowMouseCursor:
        _wake_pointer = players.pointer_position()
        players.set_pointer_position(*players.p2_half_centre())
    _woken.add(lps[1]._get_address())
    _waking = True
    _wake_started = time.monotonic()
    _wake_frame = players.frame_count()
    players.set_platform_users(1, 0)
    players.nudge_mouse(1)
    _schedule(1, "cursor wake", _finish_wake)


def _finish_wake() -> None:
    if not _waking:
        return
    if players.frame_count() <= _wake_frame:
        _schedule(1, "cursor wake", _finish_wake)  # still the menu-open frame: the nudge hasn't been read yet
        return
    players.nudge_mouse(-1)
    _end_wake("done")


@hook(f"{UI_SCRIPT}:MenuClose", Type.POST)
def on_menu_close(_obj: UObject, _args: WrappedStruct, _ret: Any, _func: BoundFunction) -> None:
    try:
        # Never leave the users swapped if the widget ticks stop. Menus also close while one opens, so only step in
        # once the wake has clearly stalled.
        if _waking and time.monotonic() - _wake_started > WAKE_STALL_SECONDS:
            _end_wake("cut short: a menu closed")
    except Exception as e:  # noqa: BLE001
        logging.error(f"{LOG_PREFIX} menu-close hook: {type(e).__name__}: {e}")


def _end_wake(reason: str) -> None:
    global _waking, _wake_pointer
    if not _waking:
        return
    _waking = False
    _scheduled[:] = [entry for entry in _scheduled if entry[1] != "cursor wake"]
    lps = players.local_players()
    if len(players.controllers()) >= 2:
        players.set_platform_users(0, 1)
    players.keep_mouse_look(0)
    if _wake_pointer is not None:
        players.set_pointer_position(*_wake_pointer)
        _wake_pointer = None
    if reason == "done":
        logging.info(f"{LOG_PREFIX} Player 2 menu cursor enabled")
    else:
        if len(lps) >= 2:
            _woken.discard(lps[1]._get_address())  # try again on P2's next menu
        logging.info(f"{LOG_PREFIX} Player 2 menu cursor wake {reason}")


def toggle_p2() -> None:
    """Add Player 2 on the main menu, or remove it if present. Says on screen what happened."""
    global _p2_dismissed, _had_p2
    try:
        if not players.on_main_menu():
            notice.show("Player 2 can only join or leave on the main menu", ["Quit to the main menu first"], error=True)
            return
        if len(players.controllers()) >= 2:
            _sp_restore()
            players.remove_p2()
            entitlements.reset()
            _p2_dismissed = True
            _had_p2 = False
            notice.show("Player 2 left", [f"Press {P2_KEY} on the main menu to add Player 2 again"])
            return
        if not players.second_gamepad_connected():
            notice.show("Player 2 needs a second controller", [
                "Turn on a second controller and press a button on it",
                "On Linux / Steam Deck: enable Steam Input for Borderlands 4",
            ], error=True)
            return
        if players.add_p2():
            _p2_dismissed = False
            _had_p2 = True
            entitlements.share_with_p2()
            notice.show("Player 2 joined", [f"Player 2 leaves: hold {LEAVE_NAME} on their controller, or press {P2_KEY}"])
        else:
            notice.show("Player 2 couldn't join", ["See the console (~) for [BL4SS] lines"], error=True)
    except Exception as e:  # noqa: BLE001
        logging.error(f"{LOG_PREFIX} add/remove Player 2: {type(e).__name__}: {e}")
        notice.show("Adding or removing Player 2 failed", [f"{type(e).__name__}: {e}"], error=True)


# The SDK's own keybinds don't fire while the title menu has the keyboard, which is exactly where Player 2 joins, so
# keys are read from the game's input each frame instead (PlayerController.IsInputKeyDown sees keys and pad buttons on
# every screen, menus included).
_keys_down: set[tuple[int, str]] = set()
_leave_held_since = 0.0


def _pressed(index: int, key: str) -> bool:
    """True on the frame a key goes down for this player."""
    pcs = players.controllers()
    if index >= len(pcs):
        _keys_down.discard((index, key))
        return False
    down = players.key_down(pcs[index], key)
    was = (index, key) in _keys_down
    if down:
        _keys_down.add((index, key))
    else:
        _keys_down.discard((index, key))
    return down and not was


@frametick.tick("bl4ss_frame")
def _frame() -> None:
    global _leave_held_since
    notice.tick()
    if _sp_restore_at and time.monotonic() >= _sp_restore_at:
        _sp_restore()
    if _pressed(0, P2_KEY):
        toggle_p2()
    # Player 2 leaves by holding Share / View on their own controller, on the main menu
    pcs = players.controllers()
    if len(pcs) >= 2 and players.on_main_menu() and players.key_down(pcs[1], LEAVE_BUTTON):
        if not _leave_held_since:
            _leave_held_since = time.monotonic()
        elif time.monotonic() - _leave_held_since >= LEAVE_HOLD_S:
            _leave_held_since = 0.0
            toggle_p2()
    else:
        _leave_held_since = 0.0


@frametick.tick("bl4ss_auto_join", every=AUTO_JOIN_EVERY_S)
def _auto_join_tick() -> None:
    if players.on_main_menu() and len(players.controllers()) == 1:
        _try_auto_join("second controller connected")


@command("bl4ss_p2", description="Add Player 2 on the main menu, or remove it if present.")
def p2_command(_args: argparse.Namespace) -> None:
    toggle_p2()


p2_button = ButtonOption(
    "Add / Remove Player 2",
    on_press=lambda _: toggle_p2(),
    description=f"On the main menu: add Player 2, or remove it if present. (Hotkey {P2_KEY}, console: bl4ss_p2)",
)


def on_enable() -> None:
    try:
        native.setter()  # one scan (a brief hitch at load) finds both native pieces, not in the middle of a travel
        if not native.login_patch_on():
            notice.show("Split-screen: this game version isn't fully supported", [
                "Player 2 can join, but a new Player 2 character may not load",
                "Check for a mod update",
            ], error=True)
        if native.setter() is None:
            notice.show("Split-screen: this game version isn't supported", [
                "Player 2 won't be able to spawn in the world",
                "Check for a mod update",
            ], error=True)
        if players.on_main_menu():
            _try_auto_join("mod enabled on the main menu")
    except Exception as e:  # noqa: BLE001
        logging.error(f"{LOG_PREFIX} enable: {type(e).__name__}: {e}")


def on_disable() -> None:
    try:
        _sp_restore()
        _swap_out("mod disabled")
        _end_wake("cut short: mod disabled")
        native.login_patch_off()
        notice.remove()
    except Exception as e:  # noqa: BLE001
        logging.error(f"{LOG_PREFIX} disable: {type(e).__name__}: {e}")


firston.ensure_on(__name__)
mod = build_mod(options=[auto_join, shared_progression_assist, p2_button])
