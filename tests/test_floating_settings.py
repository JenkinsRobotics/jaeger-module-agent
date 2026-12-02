"""Additive menu styles and independent shortcut registration."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace as NS
import sys

import pytest

from jaeger_agent.ui.settings import AppSettings, Appearance, Settings, load, save


def test_compact_menu_and_independent_shortcuts_persist(tmp_path):
    settings = Settings(
        appearance=Appearance(menu_style="compact"),
        app=AppSettings(quick_ask_hotkey="ctrl-opt-j", floating_input_hotkey="ctrl-opt-space"),
    )
    save(tmp_path / "settings.json", settings)
    assert load(tmp_path / "settings.json") == settings
    assert Appearance().menu_style == "control_center"
    assert AppSettings().floating_input_hotkey == "off"
    with pytest.raises(ValueError, match="different shortcuts"):
        AppSettings(quick_ask_hotkey="ctrl-opt-j", floating_input_hotkey="ctrl-opt-j")


def test_native_shortcuts_dispatch_independently_and_unregister(monkeypatch):
    handlers, removed, calls = {}, [], []

    def monitor(kind, handler):
        token = (kind, len(handlers))
        handlers[token] = handler
        return token

    monkeypatch.setitem(
        sys.modules,
        "AppKit",
        NS(
            NSApp=NS(setActivationPolicy_=lambda _: None),
            NSApplicationActivationPolicyRegular=0,
            NSApplicationActivationPolicyAccessory=1,
            NSEventModifierFlagControl=1,
            NSEventModifierFlagOption=2,
            NSEventModifierFlagCommand=4,
            NSEventModifierFlagShift=8,
            NSEventMaskKeyDown=16,
            NSEvent=NS(
                removeMonitor_=removed.append,
                addGlobalMonitorForEventsMatchingMask_handler_=lambda _, h: monitor("global", h),
                addLocalMonitorForEventsMatchingMask_handler_=lambda _, h: monitor("local", h),
            ),
        ),
    )
    path = Path(__file__).parents[1] / "jaeger_agent/ui/native_preferences.py"
    spec = importlib.util.spec_from_file_location("preferences_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    prefs = module.NativePreferences(
        NS(), lambda: calls.append("quick"), lambda: calls.append("floating")
    )
    values = AppSettings(
        quick_ask_hotkey="ctrl-opt-j", floating_input_hotkey="ctrl-opt-space"
    ).model_dump()
    prefs.apply(values)

    def event(code, flags=3):
        return NS(keyCode=lambda: code, modifierFlags=lambda: flags, isARepeat=lambda: False)

    for token, handler in handlers.items():
        if token[0] == "global":
            handler(event(38))
            handler(event(49))
            handler(event(49, 7))
    assert calls == ["quick", "floating"]
    floating_tokens = prefs.monitors["floating_input_hotkey"]
    prefs.apply({**values, "quick_ask_hotkey": "off"})
    assert len(removed) == 2
    assert prefs.monitors["floating_input_hotkey"] == floating_tokens


def test_native_floating_resize_stays_above_screen_bottom(monkeypatch):
    """Opening/closing controls must not drift the launcher or run off-screen."""

    def rect(x, y, width, height):
        return NS(origin=NS(x=x, y=y), size=NS(width=width, height=height))

    monkeypatch.setitem(sys.modules, "AppKit", NS(NSMakeRect=rect))
    path = Path(__file__).parents[1] / "jaeger_agent/ui/native_floating.py"
    spec = importlib.util.spec_from_file_location("jaeger_agent.ui.floating_under_test", path)
    native_floating = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(native_floating)
    calls = []
    area = rect(0, 30, 1400, 900)
    frame = rect(340, 130, 720, 160)
    native = NS(
        screen=lambda: NS(visibleFrame=lambda: area),
        frame=lambda: frame,
        setFrame_display_=lambda value, _: calls.append(value),
    )
    floating = native_floating.FloatingInput(NS(native=native))
    for invalid in (True, None, "200", float("nan"), float("inf")):
        floating.resize(invalid)
    assert calls == []
    floating.resize(490)
    assert calls[-1].origin.y == 130
    assert calls[-1].size.height == 490
    floating.resize(10000)
    assert calls[-1].size.height == 620
    assert calls[-1].origin.y + calls[-1].size.height <= area.origin.y + area.size.height
