# Jaeger Agent 1.6.0 candidate

Prepared on `dev-1.6`, based on 1.5.1. No release tag, remote push or personal
installation upgrade is implied by this document. Existing chat, voice, avatar,
scripted scenes, hardware controls and CLI/TUI entry points are retained.

## Work and recovery

The shared board covers primary work, goals, schedules, helpers, Deep Think and
messaging. Agent OEE separates availability, productive time versus available
time, run outcomes and human quality reviews. Inline chat activity is optional;
the Activity panel remains available.

Persistent runtime turns checkpoint transcript messages before dispatch and
after each tool result. Checkpoint failures stop execution rather than allowing
unrecorded work to continue. The checkpoints live in the instance's runtime
SQLite database independently of the Activity panel's retention limit.

Open an interrupted/failed/incomplete primary or scheduled receipt under Agent
space → Tasks and choose **Review recovery**. Unanswered or interrupted tool
calls are uncertain; check their actual effects and enter review notes before
continuing. Continuation is a new, linked attempt in a separate conversation,
with the saved transcript, original goal and board/schedule provenance. A board
card follows its continuation. Completed steps are evidence for the model, not
a guarantee that the model will never repeat a call. No interrupted tool is
replayed automatically. Deep Think retains its dedicated staged recovery flow.

Deleting a conversation deletes its checkpoints and disables continuation from
those receipts. Instance archives include these databases and worker artifacts.

## Worker deliverables

Settings → Helpers enables optional **isolated worker files**. `delegate_task`
accepts `mode=research` (read-only) or `mode=build` (private files plus the parent's
admitted web readers). Build mode respects the host's write policy. Optional
`files` are explicit relative paths under the main workspace to copy; credentials,
private memory and permission settings are not part of the worker environment.

Workers use the existing loop and serialized model adapter, with the configured
concurrency/time limits and a maximum of 12 tool calls. They cannot delegate,
control devices or execute host commands. File tools reject traversal, hidden
paths and symlinks and cap files/count/total bytes. Python and JSON validation is
syntax checking, not behavioral testing or a general execution sandbox.

Agent space → Sub-agents → **Review deliverables** shows file diffs and checks.
The parent can also use `delegate_review` and `delegate_publish`. Publication
requires the reviewed content token and creates a separate copy under
`workspace/delegated/<helper-id>/`; it does not overwrite project sources.

With automatic background-result review enabled, `wait=false` helpers receive a
durable delivery record at admission. Once their parent and all workers stop,
one bounded primary review turn is queued. That turn cannot delegate again.
Cancelled/remote/recursive parent work remains available for manual review.
**Stop agent work** persistently pauses automatic helper reviews; re-enable in
Helpers settings when desired. Restored instances start with it paused.

## Telegram and Discord

Configure credentials and numeric sender/chat grants under Plugins &
integrations. Two-way text chat and remote tools each remain explicit opt-ins.
Incoming messages use the existing primary queue with isolated conversation
histories; no second agent engine is created.

Authorized senders can use these controls even while a turn is running:

- `/status`: recent tasks from this sender, bot, chat and topic.
- `/cancel TASK_ID`: cancel their own task and its helpers.
- `/approvals`: their pending approvals.
- `/approve APPROVAL_ID` or `/deny APPROVAL_ID`: answer one unexpired request,
  only when **Allow approvals from the initiating chat** is enabled.
- `/help`: list available controls.

Remote approval does not confer administrator access or bypass normal tool
permissions. It is matched to the exact originating bot credential identity,
sender, chat and topic. Progress notifications are a separate setting.

Replies and notices use a durable outbox. A send interrupted by a process exit
or an unacknowledged network response becomes **uncertain**; it is not retried
automatically. Inspect **Recent deliveries**, check the actual conversation,
and explicitly retry the saved reply if needed. This retries delivery only,
not the agent task. Duplicate delivery remains possible when a service accepted
a message but lost its acknowledgement. Pending sends recheck current grants;
expired approval/progress notices are discarded.

## Qualification and remaining boundaries

Automated checks cover crash/reopen behavior, tool-effect checkpoints, path and
policy containment, changed-file review tokens, cancellation, approval scope,
deduplication, delivery uncertainty and responsive UI controls. The opt-in
`scripts/check_agent_capabilities.py` exercises the real local model in a
temporary instance, including research, helper output, schedules and goal work.

Live bot qualification requires a designated Telegram chat and Discord test
channel. No external messages or physical/Home Assistant actions are sent by
the automated suite. The application must be running for schedules and
listeners; launch-at-login is available in app settings. This release does not
add a remote authenticated web gateway, container execution for helpers,
voice/file messaging, or a signed/notarized installer. Lilith migration remains
a reviewed data copy followed by installation, not an automatic app replacement.
