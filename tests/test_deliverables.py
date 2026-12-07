"""Deliverable verification: the promised files are opened and checked."""

import hashlib
import json
import os
from types import SimpleNamespace

import pytest

from jaeger_agent.background.deepthink_runner import _all_checks, _deliverables_check
from jaeger_agent.background.deepthink_verify import settle_task
from jaeger_agent.background.deliverables import normalize_contract, verify_deliverables


def test_verified_receipt_has_size_and_sha256(tmp_path):
    (tmp_path / "out").mkdir()
    body = json.dumps({"status": "ok", "items": [1, {"n": 2}], "a/b": True}).encode()
    (tmp_path / "out" / "report.json").write_bytes(body)
    result = verify_deliverables(tmp_path, {
        "artifacts": ["out/report.json"],
        "checks": [
            {"path": "out/report.json", "pointer": "/status", "equals": "ok"},
            {"path": "out/report.json", "pointer": "/items/1/n", "equals": 2.0},
            {"path": "out/report.json", "pointer": "/a~1b", "equals": True},
        ],
    })
    assert result["status"] == "verified"
    receipt = result["artifacts"][0]
    assert receipt["sha256"] == hashlib.sha256(body).hexdigest()
    assert receipt["size_bytes"] == len(body)
    assert len(receipt["verified_checks"]) == 3


def test_missing_empty_and_mismatched_files_fail(tmp_path):
    assert verify_deliverables(tmp_path, {"artifacts": ["nope.txt"]})["status"] == "failed"
    (tmp_path / "empty.txt").write_text("")
    assert verify_deliverables(tmp_path, {"artifacts": ["empty.txt"]})["status"] == "failed"
    (tmp_path / "r.json").write_text('{"status": 1}')
    for equals in ("ok", True):  # True must not equal 1
        result = verify_deliverables(tmp_path, {
            "artifacts": ["r.json"],
            "checks": [{"path": "r.json", "pointer": "/status", "equals": equals}]})
        assert result["status"] == "failed" and "does not match" in result["error"]
    (tmp_path / "bad.json").write_text("not json")
    result = verify_deliverables(tmp_path, {
        "artifacts": ["bad.json"], "checks": [{"path": "bad.json", "pointer": "", "equals": 1}]})
    assert "could not be evaluated" in result["error"]


def test_symlinks_are_never_followed(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("x")
    root = tmp_path / "root"
    root.mkdir()
    os.symlink(outside / "secret.txt", root / "link.txt")
    os.symlink(outside, root / "dir")
    assert verify_deliverables(root, {"artifacts": ["link.txt"]})["status"] == "failed"
    assert verify_deliverables(root, {"artifacts": ["dir/secret.txt"]})["status"] == "failed"


@pytest.mark.parametrize("contract", [
    {"artifacts": ["../x.txt"]},
    {"artifacts": ["/etc/passwd"]},
    {"artifacts": [".env"]},
    {"artifacts": ["state.db"]},
    {"artifacts": ["a.txt", "A.txt"]},
    {"artifacts": []},
    {"artifacts": ["a.txt"], "command": "rm -rf /"},
    {"artifacts": ["a.txt"], "checks": [{"path": "b.txt", "pointer": "", "equals": 1}]},
    {"artifacts": ["a.txt"], "checks": [{"path": "a.txt", "pointer": "x", "equals": 1}]},
    {"artifacts": ["a.txt"], "checks": [{"path": "a.txt", "pointer": "/~2", "equals": 1}]},
])
def test_unsafe_contracts_are_rejected(tmp_path, contract):
    with pytest.raises(ValueError):
        normalize_contract(contract)
    assert verify_deliverables(tmp_path, contract)["status"] == "failed"


class _Queue:
    def __init__(self):
        self.done, self.failed, self.added = [], [], []

    def mark_done(self, task_id, result=""):
        self.done.append(result)

    def mark_failed(self, task_id, result=""):
        self.failed.append(result)

    def add(self, description, **_):
        self.added.append(description)
        return SimpleNamespace(id="dt_retry")


def _settle(tmp_path, description):
    layout, queue = SimpleNamespace(skills_dir=tmp_path), _Queue()
    task = SimpleNamespace(id="dt_1", description=description)
    action = settle_task(
        queue, layout, task, "Built it.",
        extra_check=_all_checks(None, _deliverables_check(layout, description)),
        verify=lambda *_: (True, "verified: successful write_file"))
    return action, queue


def test_deep_think_task_with_a_contract_needs_the_file(tmp_path):
    description = 'Build the skill.\nDELIVERABLES: {"artifacts": ["demo_v1/SKILL.md"]}'
    action, queue = _settle(tmp_path, description)
    assert action == "retried:dt_retry"
    assert "deliverables not verified" in queue.failed[0]
    assert "DELIVERABLES:" in queue.added[0]  # the retry keeps the contract

    (tmp_path / "demo_v1").mkdir()
    (tmp_path / "demo_v1" / "SKILL.md").write_text("# demo")
    action, queue = _settle(tmp_path, description)
    assert action == "done" and "demo_v1/SKILL.md sha256" in queue.done[0]


def test_unparseable_contract_fails_and_no_contract_is_unchanged(tmp_path):
    action, queue = _settle(tmp_path, "Build it. DELIVERABLES: {oops")
    assert action.startswith("retried") and "not valid JSON" in queue.failed[0]
    assert _deliverables_check(SimpleNamespace(skills_dir=tmp_path), "Build it.") is None
    assert _all_checks(None, None) is None
