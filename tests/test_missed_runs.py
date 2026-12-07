"""Missed-run policy: a late schedule fires once, is skipped, or catches up."""

import sqlite3
import types
from datetime import datetime, timedelta, timezone

import pytest

from jaeger_agent.memory import memory as mem
from jaeger_agent.memory import sqlite_store
from jaeger_agent.memory.missed_runs import normalize, parse

NOW = datetime(2026, 3, 10, 12, 0, 30, tzinfo=timezone.utc)


@pytest.fixture
def store(tmp_path):
    mem.bind(types.SimpleNamespace(memory_dir=tmp_path / "memory"))
    yield tmp_path
    sqlite_store.close()


def make_due(name, late, **kw):
    """A schedule whose occurrence was due ``late`` before NOW."""
    kw.setdefault("cron_expr", "* * * * *")
    mem.add_schedule(prompt="go", name=name, **kw)
    due = (NOW - late).isoformat(timespec="seconds")
    with sqlite_store.writer() as db:
        db.execute("UPDATE schedules SET next_fire_at = ? WHERE schedule_id = ?", (due, name))


def row(name):
    return sqlite_store.connection().execute(
        "SELECT * FROM schedules WHERE schedule_id = ?", (name,)).fetchone()


def test_policy_strings():
    assert normalize(None, recurring=True) == normalize("run_once", recurring=False) == ""
    assert normalize(" Skip:600 ", recurring=False) == "skip:600"
    assert normalize("catch_up:5", recurring=True) == "catch_up:5"
    for bad, recurring in (("catch_up:3", False), ("catch_up:6", True), ("skip:0", True),
                           ("skip", True), ("skip:86401", True), ("later", True)):
        with pytest.raises(ValueError):
            normalize(bad, recurring=recurring)
    assert parse("") == parse("garbage") == ("run_once", 0)
    assert parse("skip:600") == ("skip", 600)


def test_default_still_fires_once_however_late(store):
    make_due("plain", timedelta(hours=5))
    claimed = mem.claim_due_schedules(NOW)
    assert [c["name"] for c in claimed] == ["plain"]
    assert claimed[0]["missed_runs"] == "run_once"
    assert row("plain")["next_fire_at"] == "2026-03-10T12:01:00+00:00"
    assert mem.claim_due_schedules(NOW) == []


def test_skip_drops_a_run_past_its_grace_and_keeps_the_schedule(store):
    make_due("stale", timedelta(minutes=10), missed_runs="skip:60")
    make_due("fresh", timedelta(seconds=30), missed_runs="skip:60")
    make_due("plain", timedelta(minutes=5))
    # The skipped schedule sorts first; it must not consume the caller's one slot.
    assert [c["name"] for c in mem.claim_due_schedules(NOW, limit=1)] == ["plain"]
    assert [c["name"] for c in mem.claim_due_schedules(NOW)] == ["fresh"]
    stale = row("stale")
    assert stale["status"] == "active" and stale["last_fired_at"] is None
    assert stale["next_fire_at"] == "2026-03-10T12:01:00+00:00"


def test_skipped_one_shot_is_closed_without_firing(store):
    at = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    make_due("once", timedelta(hours=2), cron_expr="", at=at, missed_runs="skip:300")
    assert mem.claim_due_schedules(NOW) == []
    assert row("once")["status"] == "done" and row("once")["last_fired_at"] is None
    with pytest.raises(ValueError):
        mem.add_schedule("", "go", "bad", at=at, missed_runs="catch_up:2")


def test_catch_up_replays_missed_runs_up_to_the_cap(store):
    make_due("backlog", timedelta(minutes=10, seconds=30), missed_runs="catch_up:3")
    fired = 0
    while mem.claim_due_schedules(NOW, limit=1):
        fired += 1
        assert fired < 10
    assert fired == 3
    assert row("backlog")["next_fire_at"] == "2026-03-10T12:01:00+00:00"
    assert row("backlog")["catch_up_count"] == 0


def test_catch_up_stops_early_when_the_backlog_is_short(store):
    make_due("short", timedelta(minutes=1, seconds=30), missed_runs="catch_up:5")
    fired = 0
    while mem.claim_due_schedules(NOW, limit=1):
        fired += 1
    assert fired == 2  # 11:59 and 12:00 were missed; 12:01 is not due yet


def test_replacing_a_schedule_keeps_its_policy_unless_given(store):
    mem.add_schedule("* * * * *", "go", "keep", missed_runs="skip:60")
    assert mem.add_schedule("*/5 * * * *", "go again", "keep")["missed_runs"] == "skip:60"
    assert mem.add_schedule("*/5 * * * *", "go", "keep", missed_runs="")["missed_runs"] == "run_once"


def test_existing_database_gains_the_columns_and_keeps_its_rows(tmp_path):
    folder = tmp_path / "memory"
    folder.mkdir()
    db = sqlite3.connect(folder / "state.db")
    db.execute("""CREATE TABLE schedules (
        id INTEGER PRIMARY KEY AUTOINCREMENT, schedule_id TEXT UNIQUE NOT NULL,
        cron TEXT NOT NULL, prompt TEXT NOT NULL, next_fire_at TEXT,
        status TEXT NOT NULL DEFAULT 'active', session_key TEXT,
        created_at TEXT NOT NULL, last_fired_at TEXT)""")
    db.execute("INSERT INTO schedules (schedule_id, cron, prompt, next_fire_at, created_at) "
               "VALUES ('old', '* * * * *', 'legacy prompt', '2026-03-10T07:00:00+00:00', 'then')")
    db.commit()
    db.close()
    try:
        for _ in range(2):  # the migration is safe to run again
            mem.bind(types.SimpleNamespace(memory_dir=folder))
            assert row("old")["missed_runs"] == "" and row("old")["catch_up_count"] == 0
            sqlite_store.close()
        mem.bind(types.SimpleNamespace(memory_dir=folder))
        claimed = mem.claim_due_schedules(NOW)
        assert [(c["name"], c["prompt"]) for c in claimed] == [("old", "legacy prompt")]
    finally:
        sqlite_store.close()
