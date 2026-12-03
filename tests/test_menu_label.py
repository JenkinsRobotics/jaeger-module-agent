"""The menu bar item's text: the chosen text, and 'needs you' whatever was chosen."""
import pytest

from jaeger_agent.ui.menu_label import SHOWS, label
from jaeger_agent.ui.settings import AppSettings

READY = {"state": "standby", "label": "Standing by", "detail": "Ready for your next task.", "queued": 0, "helpers": 0}
WAITING = {"state": "waiting", "label": "Waiting for approval", "detail": "Delete the folder", "queued": 2, "helpers": 1}


def test_the_settings_offer_exactly_the_texts_the_label_knows():
    assert AppSettings.model_fields["menu_text"].annotation.__args__ == SHOWS
    assert AppSettings().menu_text == "status" and AppSettings().menu_attention and AppSettings().notify_attention


@pytest.mark.parametrize("show,text", [("status", "Ready"), ("name_status", "Lilith · Ready"), ("name", "Lilith"),
                                       ("queue", ""), ("cpu", "12%"), ("none", "")])
def test_each_choice_when_nothing_is_needed(show, text):
    shown, need, tooltip = label(show, READY, {"status": "ready"}, {"cpu_percent": 12.4}, "Lilith")
    assert (shown, need) == (text, "") and tooltip.startswith("Lilith · Standing by")


@pytest.mark.parametrize("show", SHOWS)
def test_a_waiting_approval_shows_whatever_text_was_chosen(show):
    shown, need, tooltip = label(show, WAITING, {"status": "working"}, {}, "Mochi")
    assert "needs you" in shown.lower() and need == "Waiting for approval" and "Mochi" in tooltip


def test_the_highlight_can_be_turned_off_and_the_queue_counts_helpers():
    shown, need, _ = label("queue", WAITING, {"status": "working"}, {}, "Mochi", attention=False)
    assert (shown, need) == ("3", "Waiting for approval")


def test_a_failed_start_needs_you_and_an_unreachable_service_reads_offline():
    assert label("status", {}, {"status": "error", "error": "Model file missing"}, {}, "Jaeger Agent")[:2] == ("Needs you", "Model file missing")
    assert label("status", {}, {"status": "offline"}, {}, "Jaeger Agent")[0] == "Offline"


def test_the_app_name_setting_is_empty_by_default_and_bounded():
    assert AppSettings().app_name == ""
    with pytest.raises(ValueError):
        AppSettings(app_name="x" * 41)
