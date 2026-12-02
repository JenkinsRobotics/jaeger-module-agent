"""Real operator gates include queued work, dictation and helper lifecycle."""

import pytest
from jaeger_agent.ui.service import Operator, BusyError
from jaeger_agent.ui.updates import manager


@pytest.fixture
def app(tmp_path):
    app = Operator(tmp_path, background=False)
    yield app
    app.close()


def test_queue_and_new_submission_are_blocked(app):
    updates = manager(app)
    app.jobs.put(("test",))
    with pytest.raises(ValueError, match="queued"):
        updates.gate(True)
    app.jobs.get()
    updates.gate(True)
    with pytest.raises(BusyError, match="update"):
        app.submit("Do work")
    with pytest.raises(BusyError, match="update"):
        app.start()
    updates.gate(False)
    assert not app.maintenance


def test_active_work_and_microphone_prevent_restart_admission(app):
    updates = manager(app)
    app.status = "working"
    with pytest.raises(BusyError):
        updates.gate(True)
    app.status = "stopped"
    app.microphone = object()
    with pytest.raises(ValueError, match="microphone"):
        updates.gate(True)
    app.microphone = None
