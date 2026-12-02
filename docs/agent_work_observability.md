# Agent work and utilization — dev 1.6

The desktop keeps the existing Activity panel. Settings → General → **Show tool
activity in chat** also displays expandable tool calls, command results and file
changes inside replies. Both surfaces use the same redacted receipts, linked by
request ID, including after reload. The preference defaults off and applies
without restarting the model. Older turns without request IDs are not matched by
message text; their existing Activity history remains available.

## One view of work

Agent space → Work board combines the canonical board with persistent goals,
schedules, chat/voice executions, scripted runs, Deep Think and helper receipts.
The **Work type** filter applies to both Kanban and list layouts. All goals,
cards and schedule definitions are included, alongside every active execution
and the most recent 500 run receipts. A board card is shown once with its current
receipt; earlier attempts remain in task history. Goal and schedule definitions
remain distinct from executions: a dispatched schedule is not proof of success.

These are views over the existing stores, not copied tasks. Goals and schedules
open their own controls; virtual receipt rows cannot be dragged into a fabricated
status. Goal IDs link board and Deep Think executions with their parent objective,
and helper tasks inherit the parent task and goal. The existing `board_view` tool
also exposes a compact shared-work summary through the desktop host contract.
Transient model `todo` scratchpads are not durable assignments and are not copied
into this board.

## Continuous, bounded pickup

When the primary worker is idle, it rotates between due schedules, eligible goal
steps, approved Deep Think proposals, opted-in ready cards and accepted messaging
work. A busy lane cannot
permanently monopolize admission; failure in one lane does not block other lanes.
Owner messages already in the queue take precedence. No second inference worker
is started.

For card pickup, enable **Autonomy → Run enabled cards while idle**, then enable
**Allow automatic pickup when Next** on the desired card and move it to Next.
Both permissions default off. The card lane uses an independent hourly budget
with the Autonomy page's configured step limit. Goal cadence retains its own
cooldown, hourly budget and per-goal review limit; Deep Think retains its own
approval and limits. Paused/completed goals, active helpers, microphone use and
scripted human cues block applicable automatic work. Finishing a card puts it on
review hold, not into an infinite retry cycle. Stop agent work pauses all five
automatic sources. Backup restoration also leaves automatic work and incoming
messaging disabled. See [messaging setup](messaging_personal_upgrade.md).

Scheduled → **Skill review template** fills in a weekly Monday 9 AM review in
the robot's local timezone. It is a draft until saved, and the scheduler must be
enabled separately. It asks for an evidence-based skill review and proposed
changes; it does not promise neural-weight training or automatic publication.

## Agent OEE

The work board and OEE page put a compact live status strip above the history:
Working with the current task, Standing by, Work queued, Waiting for approval,
Waiting for a cue, Sub-agents working, Starting, or Offline. Queue and active
helper counts stay visible. A failed refresh shows Connection lost rather than
continuing to present the last working state as current. It refreshes every
2.5–3 seconds while the page is open.

Agent space → **Agent OEE** offers 1-hour, 24-hour and 7-day windows, work-category
breakdowns, idle/unavailable reasons, and the enabled automatic work sources.
This is an agent adaptation, using productive utilization in place of the
[manufacturing ideal-cycle Performance factor](https://www.oee.com/calculating-oee/):

| Measure | Definition |
| --- | --- |
| Availability | Runtime available time / observed application time |
| Performance | Productive execution time / available time |
| Quality | Successful primary executions / finished primary executions |
| Agent OEE | Availability × Performance × Quality |

Available means the primary runtime is ready or working. Productive time is
wall-clock time spent executing a turn (including model/tool latency), not CPU
utilization. Waiting for tool approval is available but nonproductive. A small
observer and execution-boundary samples capture short runs; gaps over ten seconds
are excluded so application shutdown, machine sleep and unobserved stalls do not
invent uptime or downtime. Observed intervals are retained for 31 days.

Quality initially reflects execution outcomes, not an independent judgement of
deliverable correctness. In a board item's receipt, **Accept result** and **Needs
rework** record a human assessment that overrides its execution outcome for the
score. Moving a result to Done accepts it; returning it to Next records rework.
Helper outcomes are shown separately without double-counting the primary score.
Steered queue entries do not count as failed executions. Missing denominators
show “—”; legacy records do not receive fabricated timing.

## Module boundaries

- `ui/work_index.py`: source aggregation and the agent's compact read model.
- `ui/work_dispatch.py`: fair idle admission using existing execution policies.
- `ui/work_metrics.py`: observed intervals, human reviews and utilization math.
- `core/runtime_store.py`: execution provenance, timings and transcript IDs.
- `ui/src/work/`: board, source-specific details, quality review and OEE views.
- `ui/src/activity/StepList.tsx`: shared redacted activity presentation.

The model loop, tool permission checks and physical hardware policies remain
with their existing owners. The native tray and currently installed release
are not replaced by working on this isolated development checkout.

## Verification

Regression coverage includes source reconciliation, schedule-to-run links,
paused-goal admission, rotating work sources, automatic card execution through
the primary runtime, Stop behavior, transcript request IDs, exact OEE math,
short executions, approval waits and unobserved gaps. Browser coverage exercises
real deterministic tool receipts in both chat and the Activity panel, persisted
preferences, source filters, source-specific controls and 1440/700/390px layouts.
UI unit tests, TypeScript/Vite production build, changed-file Ruff and whitespace
checks are also part of the development verification. Model behavior tests use
deterministic providers; physical hardware and native microphone operation are
outside this change's acceptance run.
