# Agent space work management — December 1, 2026

Implemented in **Jaeger Agent / dev**, around the existing primary robot loop.
JaegerAI v1.0.5's Work surface is a reference; no JaegerAI runtime or virtual
office was copied. The approved macOS shell and theme variables are retained.

## Controls and backend coverage

| Surface | Working behavior |
| --- | --- |
| Work board | Existing `memory/board.json`, including cards created by agent tools and older Deep Think proposals. Five columns: Inbox (`backlog`), Next (`ready`), In progress, Waiting (`blocked`), Done. Kanban/list layouts, search, Today/due filtering, priority, tags, goal links, notes, editing and deletion. Drag cards or use the accessible column selector. |
| Project work | Save a project name, source paths/URLs and desired outcome as a Next card. Explicit assignment uses the enabled tools and current primary conversation. Saving a plan does not execute it. |
| Tasks | Primary execution receipts, results, cancellation and conversation links. Assigned cards preserve their request/session links; completed runs wait for human result review. Cards do not claim success merely because a model turn finished. |
| Sub-agents | Actual active/running/queued counts, configured concurrency, parent assignment, goal links, result details, cancellation and recent history. All active tasks remain visible beyond the 100-row recent-history window. Helpers remain bounded, read-only and share the serialized model adapter. |
| Goals / Autonomy | Explicit goal activation and per-goal opt-in, global cadence pause/enable, manual step, cooldown, hourly budget and step limit before review. Current settings and recent receipts are durable in `memory/work.sqlite3`. |
| Proposals | Existing Deep Think queue and legacy JSONL import. Add, approve, reject, assign approved work and review the result. Approval alone does not execute a task. Manual execution uses the primary agent's current model/tools. Agent board tools cannot self-approve a proposal or finalize an assigned card. |
| Files / Scheduled | Existing workspace editing/download and one-time/cron scheduling remain available. Scheduling and goal cadence share the primary worker but retain independent enablement. |
| Settings → Capability map | Searchable access map for work, tools, skills, memory, connections, models, voice, avatar, hardware, native controls and diagnostics. Developer CLI entry points and incomplete integrations are visible with their actual status. |

Registered tool operations remain accessible through the primary agent using
Chat/Tasks, with individual availability and permission controls in Tools.
The map does not claim that every developer utility has an in-app execution
form. WAV replay, speech benchmarking and deployment flags still use their
documented CLI entry points. No generic arbitrary-command endpoint was added.

## Execution and review boundaries

Cadence starts **disabled**. Existing active goals are **not enrolled** by an
upgrade. Users must enable cadence and allow steps for each active goal. It
checks the same primary queue and waits for a ready runtime, no queued requests,
no active helpers, no microphone/dictation and no waiting scripted scene.
Due scheduled work gets first opportunity on the existing idle tick.

The default cadence is 15 minutes, at most four steps per hour and three steps
per approved goal batch. A step limit or failed/interrupted/incomplete result
holds that goal for review. Goals are selected by least-recently-stepped order;
the prior result is supplied to avoid blindly repeating a step. A successful
turn does not automatically complete a goal. The user can approve another batch.

Pausing cadence prevents future steps. Stop task cancels an individual request;
Stop agent work also pauses cadence. Pausing a goal cancels its active requests
and withdraws enrollment. Cadence policy/budget receipts survive restart;
interrupted tasks are marked interrupted and held, never automatically replayed.
Background work uses the current selected conversation and existing permission
policy. There is no extra model engine, permission escalation or automatic
physical-actuation grant.

Board operations are serialized between tool/UI Board instances in the same
process. Corrupt board files raise an error instead of being silently replaced.
Editor revisions reject stale saves. Running parent tasks and their asynchronous
helpers must finish or stop before the card can be reviewed or reassigned.
Planning columns remain separate from execution status; manually moving a card
does not make a model request.

## Module boundaries

- `ui/work_board.py`: board intake, task links and result reconciliation.
- `ui/work_cadence.py`: idle admission, goal selection and bounded progression.
- `ui/work_store.py`: cadence policy and action persistence only.
- `ui/routes/work.py`: same-origin-protected HTTP controls.
- `ui/operator_work.py`: existing goals/task facade and helper snapshot.
- `ui/src/work/`: focused board/editor, sub-agent, proposal, cadence, receipt,
  navigation and page-loading components. Existing Files/Goals reuse the tabs
  and task receipt component.

## Remaining differences from JaegerAI

There is no simulated office roster, automatically invented goals, life-needs
pyramid, focus-time accounting or weekly-review generator. Autonomous goal
steps are implemented; AutoDream's full maintenance/self-improvement cycle,
automatic skill training/promotion/rollback and deep-sleep lifecycle are not.
Those boundaries are exposed in Proposals and the Capability map. Physical
robot qualification and native microphone testing remain separate.

## Verification

The isolated local Gemma acceptance run passed all **eight** cases: startup,
source research with file write/readback, model-created helper, model-created
schedule, schedule execution through the primary queue, board execution with a
reviewable workspace deliverable, automatic idle goal progression stopping at
its configured review limit, and a public documentation fetch. It uses temporary
state, restricted tool access and no physical hardware. Evidence is recorded in
`/tmp/jaeger-final-live-capabilities.json` for this run.

Backend and browser regressions cover migration, concurrent board writers,
stale edits, active helpers beyond history limits, approval gates, cancellation,
restart recovery, cooldown/hourly/step budgets, source intake, real primary-worker
execution, persistence and responsive layout. Final verification passed 920 full-suite Python tests, 87 subsequent targeted
checks, 26 UI unit tests and 39 browser tests; the production build passed. Native app gestures and physical devices are not
covered by headless browser checks.
