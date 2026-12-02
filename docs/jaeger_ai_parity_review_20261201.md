# JaegerAI parity and release review — December 1, 2026

## Scope and conclusion

Reviewed Jaeger Agent `dev` at `42b697f` against published JaegerAI
`origin/master` at `822a3437d4bb908af27959e53a7a5e92ffa0a2b6` (v1.0.5).
The existing local JaegerAI checkout is a different history, so the reference
was fetched and read in a detached checkout. Neither JaegerAI's working files
nor the robot's settings were changed. The separate 1.0.6 release branch was
not the baseline. The original audit is retained below; the completion pass documented next repairs its three priority findings. This is not full release qualification.

The core desktop import pass is complete: Pill-Bot is bundled, the advertised
model tools work standalone, scoped terminal approvals reach the desktop, and
body sessions use the shared shell/chat/activity components. This does not mean
full JaegerAI feature parity or release qualification. Resource lifecycle,
channel ingress, research/learning and physical-device qualification remain below.
Registration counts and passing schema checks do not prove a tool can execute.

## Completion pass — December 1, 2026

- **Standalone services:** model tools and Settings share inventory, registered
  folders, GGUF header checks and atomic/cancellable downloads. The two download
  presets come from the pinned reference. Header validation is not a full tensor
  integrity or model-loading test. No multi-gigabyte weights were downloaded in
  the review; HTTP success, truncation, invalid data and cancellation used fixtures.
- **Host contracts:** plugin discovery shares the operator's connections/presets
  and retains installed messaging module and manifest requirements. Presence is
  not connection readiness. Identity changes use the host's settings callback and
  refresh the name between turns without deleting conversation history. Diagnostics
  use the same model-free selfcheck as CLI/Settings. Optional legacy host imports
  remain in other paths: the boundary budget fell from 31 imports/18 files to
  19 imports/13 files; zero JaegerAI coupling is not claimed.
- **Scoped approvals:** only external effects and the explicit software operations
  `shell.run_shell` / `models.download_model` reach the default desktop provider.
  Exact arguments are shown first. Explicit host policy, read-only/paused mode,
  hardline checks and hardware authority remain effective. Harmless terminal
  execution and rejection were exercised in temporary test workspaces.
- **One presentation:** the old `RobotApp`, `Chat` and `Home` implementation was
  removed. A body capability adapter uses the common shell, composer, Markdown,
  message controls and Activity view while retaining its existing worker, stage,
  audio and page contracts. Body events receive window-local display correlation;
  they are not represented as persisted operator task IDs. New chat switches that
  existing worker's session and clears the view only after acknowledgment. Unsupported
  body-host controls/history are not advertised as available.
- **Quality fixes:** stale integration selections recover after reload, saves are
  verified after their actual response, and concurrent body/avatar session changes
  preserve the active switch reservation. Shared services, host adapters, routes,
  download jobs and UI components remain separate modules.

Verification after the fixes: **975 Python tests**, **56 UI unit tests** and
**27 distinct browser scenarios** passed (29 executions, including two repeated
import checks). Production build/typecheck, changed-file Ruff and diff checks
passed. Browser coverage includes commands in main/Quick Ask/TUI, queue/steering,
Settings containment, integration conflicts/list/detail views, Outputs and body
conversation switching; desktop and 390px layouts were inspected. The test process
still prints an upstream `pywhispercpp` destructor exception during interpreter
teardown after success, plus three MCP deprecation warnings. Hardware behavior,
live external credentials and real model-download throughput were not tested.

The three original priority findings below are resolved by this completion pass;
their reproduction details describe the pre-fix state.

## Priority findings

### Resolved P1: advertised model tools depended on JaegerAI internals

`jaeger_agent/tools/models.py:list_models` imports
`jaeger_ai.core.models.model_resolver`. In the actual standalone operator Python,
calling this read-only function raises `ModuleNotFoundError: No module named
'jaeger_ai'`. Nevertheless `/api/tools` reports it as available and enabled.

`download_model` has the same source dependency, and `model_location` depends on
JaegerAI schemas and its global `_pipeline`. Those mutating functions were not
executed during this review. The desktop model picker has a separate, working
catalog in `ui/operator_catalog.py:models`; this finding does not mean that
selecting the local Gemma model is broken.

Other legacy paths also merit cleanup: identity, persona, diagnostics, benchmark
and plugin/messaging tools contain optional JaegerAI imports. Not all of these
were executed or proven broken. The read-only legacy `list_plugins()` returned
an empty list in the standalone environment; it does not use the new desktop
integration service as its source of truth.

Required follow-up: use supported Agent/host services for both UI and tools;
declare dependencies honestly and test execution in an environment without
JaegerAI installed. Installing JaegerAI merely to satisfy these imports would
preserve the wrong ownership boundary.

### Resolved P1: terminal approval had no default desktop path

The live catalog reports `terminal` as available and enabled. Its description
promises a prompt, and `tools/code.py:_t_terminal` calls `run_shell`, which
requires `PRIVILEGED` permission. `ui/permissions.py:tool_policy` forwards the
desktop's default confirmation requests only for `EXTERNAL_EFFECT`. Privileged
requests fall through to the host's default deny policy.

A standalone policy-only reproduction returned:

```text
PermissionDenied confirmation refused for shell.run_shell (tier PRIVILEGED)
desktop approval requests []
```

No command was run. The live host mode was `NORMAL`, tools were enabled, and
read-only mode was off. This fails closed; it is an unusable approval path, not
an authorization bypass. Permission metadata is also empty on the registered
terminal wrapper, so the inventory cannot explain the actual requirement.

Required follow-up: expose the effective restriction and supply an explicit,
scoped operator approval path where the host permits it. Keep hardline checks,
read-only helpers and physical hardware authority intact. Do not turn all
privileged requests into unconditional approvals.

### Resolved P2: a second body UI remained

`ui/src/main.tsx` still selects `robot/RobotApp.tsx` when `/ui/config` returns
`runtime: body`; otherwise it uses the main `App`. The body UI has separate
chat, navigation and settings components. It is not another primary agent
loop, but it is another main presentation path, contrary to the requested
single standardized UI. Quick Ask, the menu and output windows are secondary
surfaces and do not create this problem. The explicitly retained TUI is separate.

Required follow-up: make the common shell support the body host through its
supported contracts, preserving embedded controls before retiring duplication.

## Coverage and useful remaining imports

Paths in the reference column are relative to the pinned JaegerAI source above.
Reference code presence is evidence for comparison, not a claim that every
JaegerAI service has been qualified end to end on this machine.

| Area | Agent today | Remaining useful capability | JaegerAI reference |
| --- | --- | --- | --- |
| Chat and activity | Saved conversations/tabs, queue/steering, inline model/voice controls, correlated tool receipts and bounded file diffs | Image/camera message input; integrated browser/artifact workspace; project/milestone checkpoints. Current attachments insert bounded text, and command output arrives at completion rather than streaming. | Nexus web UI; `packages/jaeger-gateway/src/jaeger_gateway/checkpoints.py` |
| Agent space | Workspace files, persistent goals, Kanban/list/time views, task receipts, schedules, bounded helpers, opt-in cadence | Quiet/active hours, resource-aware admission and deeper background research workflows | `packages/jaeger-ui-features/src/pages/GatewaySettingsPages.tsx`; orchestration governor |
| Models | Local Gemma default, shared UI/tool discovery, registered folders, download/cancel, basic GGUF header checks, sampling and run budgets | Full tensor/cache integrity, running-model unload, provider health/usage/cost, comparison and primary/fallback routing. | `packages/jaeger-ui-features/src/pages/ModelsPage.tsx`; `packages/jaeger-models/src/jaeger_models/{cache_health,hybrid_routing,provider_telemetry}.py` |
| Resources | Host charts/process inventory and basic runtime limits | Shared heavy-model leases, pressure-triggered throttling/unload and coordinated lifecycle controls | `packages/jaeger-orchestration/src/jaeger_orchestration/governor.py` |
| Permissions | Read-only mode, per-tool admission, MCP grants and one-action external/scoped software approvals | Reusable scoped/expiring grants, folder grants and associated audit/limits | `packages/jaeger-gateway/src/jaeger_gateway/authorized_tasks.py` |
| Integrations | Configurable HTTP/stdio MCP, list/card/details views, discovery/grants; Discord/Slack outbound tools | Inbound channel supervision, durable outbox/retry/delivery receipts, additional channel setup. Current desktop has zero configured connections. | `packages/jaeger-channels/src/jaeger_channels/{adapters,relay}.py` |
| Integration presets | Aether, Discord, Slack, REA, Minecraft, Blender, Resolve, Home Assistant, fal.ai and custom MCP | Apple Home/HomeClaw setup and broader channel/device adapters. Minecraft/creative presets require a separate working bridge; a card is not an installed bridge. | `packages/jaeger-ui-features/src/pages/IntegrationsPage.tsx` |
| Research / production | General web tools, file deliverables and human-scripted Animatronics | Saved research reports with sources; YouTube reference library, captions/intake, scene/pacing analysis and style briefs | `packages/jaeger-orchestration/src/jaeger_orchestration/deep_research.py`; `packages/jaeger-youtube/src/jaeger_youtube/research.py` |
| Memory / learning | Facts editor, retrieval/history tools; manual skill authoring, proposal/benchmark/package building blocks | Learned-memory inspection/provenance/consolidation and connected AutoDream maintenance/proposal review | `packages/jaeger-memory/src/jaeger_memory/learning.py`; `packages/jaeger-cognition/src/jaeger_cognition/autodream.py` |
| Browser / remote devices | Browser automation tool and host-dependent remote command tools | Embedded supervised browser, browser history/vault and remote-device enrollment/status workflows | UI `BrowserPane` / `BrowserSettings`; gateway remote-device settings |
| Import / migration | Configuration import, personal skills and validated instance archive/restore on next launch | Preview/import instructions and skills from other agent formats, with permissions kept separate | `packages/jaeger-skills/src/jaeger_skills/importer.py` |
| Voice | Dictation, speaking controls and half-duplex microphone mode | Full continuous/interruptible voice experience and camera/vision UX, plus perceptual/device qualification | Nexus voice/camera controls; current Agent `ui/src/VoiceButtons.tsx` explicitly describes half duplex |
| Avatar stage | Pack library, shared outputs, square Jaeger default; separate Pill-Bot capsule/screen pack with speech, emotions, waveform and clock | Full JaegerAI AffectEngine/objective mapping and host telemetry HUD integration remain separate | `jaeger_ai/interfaces/nexus/avatars/jaeger/avatar.yaml` and Nexus web avatar renderer |
| Smaller settings | Grouped persistent settings, appearance, shortcuts, basic completion notifications | Follow-up suggestions, wake-lock and finer notification/completion/approval sound controls | `packages/jaeger-ui-features/src/pages/GatewaySettingsPages.tsx` |

The original audit found 57 packs / 113 looks, including Vita. The Pill-Bot import adds one separate pack and four looks (58 / 117). JaegerAI's
release headline mentions 63 avatars, but its checkout contains only three
canonical bundled `avatar.yaml` files and also discovers user/sibling packs.
Those totals are not comparable; this review does not claim that exactly six
packs are missing. The Pill-Bot renderer gap is now closed by JaegerAnimation 0.7 and the bundled `pill_bot` pack.

## Unfinished requirements beyond reference parity

- Full Agent deep sleep (suspend/unload/wake) is not implemented. Stop, muted
  microphone and idle cadence are not substitutes. This audit did not establish
  full deep sleep as a working feature in the published JaegerAI baseline either.
- AutoDream in JaegerAI supplies maintenance and skill proposals with structural
  validation/approval. It is not proof of neural-weight training or a complete
  automatic benchmark/promote/rollback pipeline. Agent has manual building blocks,
  not that complete autonomous learning lifecycle.
- Schedules require a running service. OS wake, restart recovery and exactly-once
  execution across crashes need separate qualification.
- Instance ZIP backup/import/restore is now available, with private credentials
  optional and external models/avatar libraries excluded. Deployment,
  clean-machine installation and an actual update installer remain release work;
  the current update view compares versions/branches.
- Physical robot outputs, actuators, LED/NeoPixel devices, camera/audio behavior
  and human-perceived lip sync need hardware testing. Desktop tests do not certify
  the physical robot.

## Deliberate differences to preserve

Keep the existing single primary robot loop, local Gemma default, bounded helpers,
pack-owned avatar assets and host-owned physical permissions. Do not import a
second primary engine, cloud-first defaults or duplicate Studio/Nexus shells.
The virtual-office workforce/rooms and personal life-needs pyramid are optional
product features, not required robot parity. Shared capabilities should be added
behind contracts and exposed through the existing organized UI.

## Original audit verification (before the completion pass)

- Fetched the current published JaegerAI branch and inspected the pinned source.
- Read current Agent implementation, prior implementation audits and capability
  limitations; did not treat older “missing” tables as current without checking.
- Live read-only checks: `ready`, `llama_cpp`, `gemma-4-E4B-it-Q4_K_M`, zero queued
  messages, 105 catalog tools, zero integration connections, host mode `NORMAL`.
- CLI selfcheck: 19 checks passed; 93 CLI tools and 107 skills, with 17 skills
  reporting host requirements. Dynamic desktop tools explain a different count.
- Reproduced the read-only model import failure and the policy-only terminal
  denial in the installed operator Python. No shell command, outgoing message,
  model download, robot motion or new live model turn was executed.
- No application code or settings changed. Earlier regression and real-Gemma
  results remain recorded in STATUS; the full suite was not rerun for this audit.

Next work: coordinated model/resource lifecycle, inbound channels,
research/YouTube and memory/learning. Treat continuous voice/vision as
explicit follow-up work, with device and clean-install acceptance before release.

## Desktop follow-up — December 1, 2026

Whole-avatar selection, staged Deep Think execution, instance archives and scoped
Home Assistant/fal adapters are now wired into Operator. This updates the original
audit's manual proposal and configuration-only export limitations. See
[behavior and remaining limits](desktop_avatar_deepthink.md). Deep sleep and a full
autonomous learning lifecycle remain unimplemented; no absolute parity claim is made.
