"""
On-screen messages: a short box near the top of the screen ("Player 2 joined"), so nothing the mod does or refuses
to do is only visible in the console.

Adapted from bl4-fix's Build Presets notice (github.com/flameaway/bl4-fix, GPL-3.0): plain UMG built in code, a
translucent box with a title and up to three detail lines, hit-test invisible (it never takes input), hidden again a
few seconds later by tick(). Its name has a fixed prefix so a later copy of this module (hot reload) finds and removes
one an older copy left on screen.
"""

from __future__ import annotations

import time
from typing import Any

import unrealsdk
from unrealsdk import logging
from unrealsdk.unreal import WeakPointer

LOG_PREFIX = "[BL4SS]"
Z_ORDER = 25
WIDGET_NAME = "BL4SS_Notice"
COLLAPSED, HIT_TEST_INVISIBLE = 1, 3
SHOW_S = 4.0
SHOW_LONG_S = 8.0
MAX_DETAILS = 3
# UMG colors are linear
BACKGROUND = (0.0012, 0.0052, 0.0098, 0.88)
ACCENT = (0.212, 0.723, 1.0, 1.0)
ACCENT_ERROR = (1.0, 0.147, 0.093, 1.0)
TITLE = (0.776, 0.693, 0.617, 1.0)
DETAIL = (0.745, 0.366, 0.107, 1.0)


def _new(path: str, outer: Any) -> Any:
    return unrealsdk.construct_object(unrealsdk.find_object("Class", path), outer)


def _vec2(x: float, y: float) -> Any:
    return unrealsdk.make_struct("Vector2D", X=float(x), Y=float(y))


def _color(rgba: tuple[float, ...]) -> Any:
    return unrealsdk.make_struct("LinearColor", R=rgba[0], G=rgba[1], B=rgba[2], A=rgba[3])


def _slate(rgba: tuple[float, ...]) -> Any:
    return unrealsdk.make_struct("SlateColor", SpecifiedColor=_color(rgba))


_strays_checked = False


def _remove_strays() -> None:
    """Removes notices left by an earlier copy of this module (once per module load: find_all walks every object)."""
    global _strays_checked
    if _strays_checked:
        return
    _strays_checked = True
    for widget in unrealsdk.find_all("UserWidget", exact=True):
        if widget.Name.startswith(WIDGET_NAME) and widget.IsInViewport():
            widget.RemoveFromParent()


class _Notice:
    widget = WeakPointer()
    owner = WeakPointer()
    lines: list[Any] = []  # noqa: RUF012
    accent = WeakPointer()
    hide_at = 0.0

    @classmethod
    def build(cls, pc: Any) -> Any:
        _remove_strays()
        # A fresh name each time: reusing one an old (removed, not yet collected) widget has would make Unreal
        # recycle that object in place
        name = f"{WIDGET_NAME}_{time.monotonic_ns() % 10**12}"
        widget = unrealsdk.construct_object(unrealsdk.find_object("Class", "/Script/UMG.UserWidget"), pc, name)
        tree = widget.WidgetTree = _new("/Script/UMG.WidgetTree", widget)
        canvas = _new("/Script/UMG.CanvasPanel", tree)
        tree.RootWidget = canvas

        box = _new("/Script/UMG.Border", tree)
        box.SetBrushColor(_color(BACKGROUND))
        box.SetPadding(unrealsdk.make_struct("Margin", Left=22.0, Top=12.0, Right=22.0, Bottom=12.0))
        box.SetVisibility(HIT_TEST_INVISIBLE)
        canvas.AddChild(box)
        slot = box.Slot
        top = _vec2(0.5, 0.08)
        slot.SetAnchors(unrealsdk.make_struct("Anchors", Minimum=top, Maximum=top))
        slot.SetAlignment(_vec2(0.5, 0.0))
        slot.SetAutoSize(True)

        column = _new("/Script/UMG.VerticalBox", tree)
        box.SetContent(column)
        accent = _new("/Script/UMG.Border", tree)
        accent.SetBrushColor(_color(ACCENT))
        column.AddChild(accent)
        accent.Slot.SetPadding(unrealsdk.make_struct("Margin", Bottom=8.0))
        spacer = _new("/Script/UMG.Spacer", tree)
        spacer.SetSize(_vec2(1.0, 3.0))
        accent.SetContent(spacer)

        cls.lines = []
        for i in range(1 + MAX_DETAILS):
            text = _new("/Script/UMG.TextBlock", tree)
            font = text.Font
            font.Size = 28 if i == 0 else 20
            text.SetFont(font)
            text.SetColorAndOpacity(_slate(TITLE if i == 0 else DETAIL))
            text.SetVisibility(HIT_TEST_INVISIBLE)
            column.AddChild(text)
            cls.lines.append(WeakPointer(text))
        cls.accent = WeakPointer(accent)

        widget.SetVisibility(HIT_TEST_INVISIBLE)
        widget.AddToViewport(Z_ORDER)
        return widget

    @classmethod
    def remove(cls) -> None:
        if (widget := cls.widget()) is not None:
            widget.RemoveFromParent()
        cls.widget = WeakPointer()
        cls.owner = WeakPointer()
        cls.lines = []
        cls.hide_at = 0.0


def show(title: str, details: list[str] | None = None, *, error: bool = False) -> None:
    """Shows a message on screen (and in the log). Never raises: a message must not break what it reports."""
    log = logging.warning if error else logging.info
    log(f"{LOG_PREFIX} {title}" + (" | " + " | ".join(details) if details else ""))
    try:
        from . import players  # noqa: PLC0415 - players imports nothing from here; avoids a cycle at load

        pcs = players.controllers()
        if not pcs:
            return
        pc = pcs[0]
        widget = _Notice.widget()
        if widget is None or _Notice.owner() is not pc:
            _Notice.remove()
            widget = _Notice.build(pc)
            _Notice.widget = WeakPointer(widget)
            _Notice.owner = WeakPointer(pc)
        texts = [title, *(details or [])[:MAX_DETAILS]]
        for i, ref in enumerate(_Notice.lines):
            line = ref()
            if line is None:
                continue
            if i < len(texts):
                line.SetText(texts[i])
                line.SetVisibility(HIT_TEST_INVISIBLE)
            else:
                line.SetVisibility(COLLAPSED)
        if (accent := _Notice.accent()) is not None:
            accent.SetBrushColor(_color(ACCENT_ERROR if error else ACCENT))
        widget.SetVisibility(HIT_TEST_INVISIBLE)
        _Notice.hide_at = time.monotonic() + (SHOW_LONG_S if error or details else SHOW_S)
    except Exception as e:  # noqa: BLE001
        logging.error(f"{LOG_PREFIX} couldn't show a notice: {type(e).__name__}: {e}")


def tick() -> None:
    """Hides the notice once its time is up. Call every frame."""
    if _Notice.hide_at and time.monotonic() > _Notice.hide_at:
        _Notice.hide_at = 0.0
        if (widget := _Notice.widget()) is not None:
            widget.SetVisibility(COLLAPSED)


def remove() -> None:
    _Notice.remove()
