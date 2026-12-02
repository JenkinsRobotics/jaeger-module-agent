"""Real, deterministic tool execution in a temporary workspace for UI evidence."""
import json
from pathlib import Path
import tempfile
import time
from pydantic import BaseModel
from jaeger_agent import JaegerAgent, ProviderAdapter, ToolDef
from jaeger_agent.core.workspace import DefaultWorkspace, bind
from jaeger_agent.core.tool_activity import ToolActivity
from jaeger_agent.loop.callbacks import AgentCallbacks
from jaeger_agent.tools.files import file_write, edit_file
from jaeger_agent.tools.code import run_shell
from jaeger_os.core.safety.permissions import PermissionPolicy, use_policy


def evidence(root):
    bind(DefaultWorkspace(Path(root)).create())
    rows = []
    def emit(name, data):
        rows.append({"request_id": "activity-review", "event": "tool", "text": name, "data": data, "at": time.time()})
    rows.append({"request_id": "activity-review", "event": "user", "text": "Prepare the episode outline and check it", "at": time.time()})
    class Write(BaseModel):
        path: str
        content: str
    class Edit(BaseModel):
        path: str
        old: str
        new: str
    class Shell(BaseModel):
        command: str
    commands = [
        ("write_file", {"path": "workspace/episode.md", "content": "# Robot episode\n\nOpening scene\nMeet Jaeger.\n"}),
        ("patch", {"path": "workspace/episode.md", "old": "Opening scene", "new": "Opening scene — lights on"}),
        ("run_shell", {"command": "printf 'Outline check complete\\n'"}),
        ("run_shell", {"command": "printf 'Missing optional sound effect\\n' >&2; exit 2"}),
        ("patch", {"path": "workspace/episode.md", "old": "Not present", "new": "No change"}),
    ]
    class Model(ProviderAdapter):
        name = "activity-fixture"
        replies = iter([{"role": "assistant", "tool_calls": [{"id": "model-id", "name": name, "arguments": args}]} for name, args in commands] + [{"role": "assistant", "content": "The outline is ready; the optional sound effect is missing."}])
        def format_messages(self, messages, tools, system): return messages
        def call(self, formatted, interrupt_event, **kwargs): return next(self.replies)
        def parse_response(self, raw): return raw
        def supports(self, feature): return False
    class ApproveFixture:
        def confirm(self, request): return True
    agent = JaegerAgent(adapter=Model(), tools=[ToolDef("write_file", "Write", Write, file_write),
        ToolDef("patch", "Edit", Edit, edit_file), ToolDef("run_shell", "Command", Shell, run_shell)],
        callbacks=AgentCallbacks(tool_event=ToolActivity(emit)), max_iterations=8)
    with use_policy(PermissionPolicy(confirmation=ApproveFixture())):
        agent.run_turn("Prepare the outline")
    rows.append({"request_id": "activity-review", "event": "done", "data": {"outcome": "completed"}, "at": time.time()})
    return rows


if __name__ == "__main__":
    import sys
    with tempfile.TemporaryDirectory(prefix="jaeger-activity-evidence-") as folder:
        Path(sys.argv[1]).write_text(json.dumps(evidence(folder)))
