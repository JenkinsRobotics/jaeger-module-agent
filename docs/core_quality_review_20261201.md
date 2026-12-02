# Core and capability review — December 1, 2026

Target: **Jaeger Agent, dev**, following commits `de8afa1` and `7483471`.
JaegerAI, JaegerAvatar and Mochi are reference repositories, not edit targets.

## Organization

The public APIs and the existing primary agent loop are retained. Implementation
is separated by responsibility, with explicit calls and a single owner of shared
state; no new primary runtime or dynamic mixin dispatch was introduced.

| Entry point | Responsibility | Implementation modules |
|---|---|---|
| `loop/jaeger_agent.py` | Per-conversation state, API and tool catalog | `turn.py`, `inference.py`, `dispatch.py`, `transcript.py`, `support.py` |
| `core/engine.py` | Multimodal composition, loading and public API | `runtime_brain.py`; `multimodal/hearing.py`, `conversation.py`, `speech_output.py`, `scene_player.py`, `lifecycle.py`, `nodes.py` |
| `ui/service.py` | Operator state, locks and event stream | `operator_jobs.py`, `operator_runtime.py`, `operator_conversations.py`, `operator_config.py`, `operator_catalog.py`, `operator_work.py` |
| `ui/src/App.tsx` | Shell, routing and conversation orchestration | `operator-pages/` owns individual screens and their queries; `types.ts` owns shared contracts |

Before this review these four files were 2,039, 1,657, 726 and 1,519 lines.
They are now 605, 575, 267 and 417 lines respectively. Their responsibilities
now live in focused modules. Existing public/private
compatibility entry points remain forwarding methods, so hosts and tests retain
one state owner. New behavior belongs in the responsible module, not the facade.
The remaining large Markdown parser files under `ui/src/vendor/` are vendored
parser implementations and were not rewritten as application code.

## Findings fixed

- **Desktop local writes were refused by the default library policy.** The desktop
  now supplies a turn-scoped policy permitting enabled local write tools, while
  external/hardware/privileged requests retain the host policy. Embedded runtimes
  keep their caller’s policy unless one is supplied. Helpers have a separate
  read-only permission scope; parallel calls preserve their context.
- **Read-only tool access was a snapshot.** Newly loaded helpers or integrations
  could fall outside the disabled-name list. `read_only_tools` now filters every
  configured catalog by explicit read metadata. The UI reports effective access.
- **Failed schedule dispatch consumed one-shot work.** A rejected queue submission
  now restores its own claim; active helpers defer scheduling. Queue admission
  also refuses a full queue before recording work and cleans up failed admission.
- **Archived skills remained discoverable.** Discovery excludes hidden archives
  and linked trees, and notices provenance changes. Re-archiving the same version
  preserves both copies instead of deleting an existing archive.
- **Skill paths and package metadata could escape their roots.** Skill names and
  package output names are validated; linked skill payloads/output paths are
  refused. Benchmarks reject malformed, non-finite and out-of-range scores.
- **Four advertised controls called JaegerAI globals.** The legacy runtime-mode
  and autonomy profile tools are no longer advertised by standalone Agent. Their
  compatibility calls return an explicit unsupported result and change no state.
  Packaging also no longer imports JaegerAI identity/schema code. Remaining
  optional app imports are tracked by the reduced boundary ratchet (31/18).
- **Component extraction changed CSS ordering.** `ui/src/theme-order.ts` now
  fixes the cascade independently of component imports. The production CSS is
  byte-for-byte identical to the previous commit’s approved Mac styling.
- The skill improvement pipeline document claimed automatic regression rollback
  that the implementation did not provide. It now distinguishes tested building
  blocks from the unfinished autonomous workflow.

## Verification and limits

| Capability | Evidence | Limit |
|---|---|---|
| Primary agentic tasks | Real local Gemma read a controlled HTTP source, calculated a total, wrote a report and read it back; actual tool receipts checked | A bounded acceptance case, not general reliability certification |
| Research | Model used page extraction; separate public Python documentation fetch succeeded | Search-provider availability and broad research quality are not qualified |
| Schedules | Model created a one-shot task and listed it; scheduler executed it through the primary queue; dispatch failure and helper deferral regression tests | Scheduler runs while the desktop service is running, with automation enabled; no OS-level wake or crash-exactly-once guarantee |
| Helpers | Real model called `delegate_task`; child independently fetched the source and returned evidence; unit tests cover capacity, cancellation and tool restrictions | Read-only, temporary children sharing serialized inference; no autonomous virtual office |
| Goals | Existing tests exercise persistent goals, primary-queue steps and pause/cancel behavior | No claim of unattended completion of arbitrary long goals |
| Skills | Real subprocess benchmark scores/history, smoke check and package creation; discovery, archival and path regressions | Not neural-weight training; no complete automatic propose/evaluate/promote/rollback loop |
| Avatar and scripted scenes | Engine tests cover speech/playback clock, mouth frames, cancellation and human cues; browser suite exercises real pack rendering, representations and switching | Human-perceived lip sync, physical displays/LEDs and moving robot hardware still need device qualification |
| Deep sleep | Review found the old tool controlled JaegerAI, not Agent; regression test proves it is no longer offered or executed | **Not implemented as a standalone Agent mode.** Quiet scheduled work vs full suspension/unload remains a product decision; microphone-off and Stop are not represented as deep sleep |

The real-model checker is `scripts/check_agent_capabilities.py`. It creates a
fresh temporary instance, exposes only scoped file/research/scheduling tools and
bounded helpers, and never touches the live robot's settings or conversation.
Run it with the installed Agent Python and `--output /tmp/agent-review.json`;
`--model /path/to/model.gguf` is optional. It uses the desktop’s actual permission policy, with an explicit tool allowlist
limiting this check to file, research and scheduling operations.

Benchmarks and smoke tests execute skill-authored Python. They are trusted-code
checks under the existing permission model, not a sandbox for arbitrary downloads.

## Check results

- Full Python regression suite: **864 passed**.
- UI: **24 unit checks** and **25 browser checks**, including responsive pages,
  settings, conversation/history, access policy and real avatar pack routes.
- TypeScript typecheck and production bundle build passed.
- CLI selfcheck: **19 checks passed**.
- Isolated local Gemma acceptance: **6 of 6 cases passed**, including actual
  extraction/write/read tool receipts.
- Scoped Ruff checks and `git diff --check` passed.

Non-failing dependency noise remains: MCP transport deprecation messages, a
pywhispercpp destructor warning during interpreter shutdown, and animation-host
BrokenPipe logs when browser navigation closes requests. These are not reported
as physical-device or perceptual animation qualification.

Native restart check passed: Gemma ready; settings bytes, selected conversation,
its messages and the set of 12 saved conversations preserved. No live task was
submitted during that check.
