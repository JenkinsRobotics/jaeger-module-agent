from types import SimpleNamespace as NS
import sys

from jaeger_agent.ui import system_monitor as monitor


def test_process_counters_are_bounded_handle_pid_reuse_and_never_read_commands(monkeypatch):
    monkeypatch.setattr(monitor, "_stamp", 0)
    monkeypatch.setattr(monitor, "_previous", {})
    monkeypatch.setattr(monitor, "identity", lambda: {"os_name": "Test OS"})
    now, cpu, created = [100.0], [10.0], [1.0]
    monkeypatch.setattr(monitor.time, "monotonic", lambda: now[0])
    def processes(attrs):
        assert set(attrs) == {"pid", "name", "memory_info", "cpu_times", "create_time"}
        return [NS(info={"pid": i, "name": f"process-{i}", "memory_info": NS(rss=i * 1024**2),
                         "cpu_times": NS(user=cpu[0], system=0), "create_time": created[0]}) for i in range(1, 30)]
    monkeypatch.setitem(sys.modules, "psutil", NS(
        virtual_memory=lambda: NS(available=4 * 1024**3), swap_memory=lambda: NS(total=2 * 1024**3),
        cpu_count=lambda logical=True: 4 if logical else 2, boot_time=lambda: 0, process_iter=processes))
    first = monitor.sample()
    assert len(first["processes"]) == 9
    assert first["processes"][0]["pid"] == 29
    assert all(p["cpu_percent"] is None for p in first["processes"])
    now[0], cpu[0] = 104, 12
    assert all(p["cpu_percent"] == 50 for p in monitor.sample()["processes"])
    now[0], created[0] = 108, 2
    assert all(p["cpu_percent"] is None for p in monitor.sample()["processes"])


def test_monitor_reports_missing_dependency(monkeypatch):
    monkeypatch.setattr(monitor, "_stamp", 0)
    monkeypatch.setitem(sys.modules, "psutil", None)
    result = monitor.sample()
    assert result["processes"] == [] and "monitor_error" in result
    assert "cpu_threads" not in result


def test_icon_preview_is_validated_and_does_not_change_saved_appearance():
    import pytest
    from jaeger_agent.ui.identity import image, asset_path
    operator = NS(settings=NS(appearance=NS(menu_icon="legacy")), avatar=NS(thumbnail=lambda: b"avatar-png"))
    assert image(operator, "menu", "shield") == asset_path("shield", "menu").read_bytes()
    assert image(operator, "menu", "avatar") == b"avatar-png"
    assert operator.settings.appearance.menu_icon == "legacy"
    with pytest.raises(ValueError):
        image(operator, "menu", "../../outside")
