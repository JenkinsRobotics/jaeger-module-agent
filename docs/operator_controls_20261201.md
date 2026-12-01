# Operator organization and control coverage — December 1, 2026

Implemented in **jaeger-module-agent, branch dev**, following `de8afa1`.
The supplied Codex screenshots guide the navigation and macOS presentation.
JaegerAI v1.0.5 is a source reference; neither JaegerAI nor JaegerAvatar was
modified. The existing primary robot runtime remains the execution owner.

## Navigation and working surfaces

| Section | Working controls |
| --- | --- |
| Chat | Independent saved conversations, tabs, searchable history, pin/folder organization and inline model/voice/tool controls retained. |
| Agent space | Actual workspace files, revision-checked text editing, tasks/helper receipts and persistent goals. |
| Scheduled | Create one-time or cron tasks, edit, pause, resume, cancel and inspect dispatch history. |
| Customize | Existing MCP integrations, explicit tool grants, installed/personal skills and tool permissions. |
| Animatronics | Stage, exact scripted dialogue, expression/action/timing cues, human cue continuation, scene library, motion scripts and bitmap editing. |
| Robot | Connected capabilities, outputs and system/runtime controls. |
| Avatar | Pack library and assets; shared pack renderer and output contracts. |
| Settings | Searchable, grouped index of the app and runtime controls below. |

These reuse existing services. There is no simulated workforce or second agent
engine. Customize lists actual supported connections rather than a decorative
marketplace. The imported body-launcher screen remains a separate host surface;
this navigation update does not claim to have eliminated that implementation.

Schedules are disabled by default. When enabled, the existing primary worker
claims one due item while ready and idle, with microphone capture off and no
waiting scene. It submits into the selected conversation. Pausing the agent
leaves due work pending. A schedule marked dispatched means it reached the
queue; its task receipt records execution success or failure. Schedules do not
promise exact wall-clock delivery or crash-proof exactly-once execution.

The stage validates scene syntax, saves actual `.scene` files and uses the
existing voice/animation engine. It does not ask a model to invent dialogue.
`listen` pauses for a spoken or typed human cue; Stop clears the waiting scene.
Pack-specific actions are checked again during playback. Editors retain unsaved
drafts in the current window and confirm before replacing an open draft. Motion
scripts use their existing virtual player; physical hardware playback is not
qualified by this review.

## Settings coverage

| Group | Pages and behavior |
| --- | --- |
| App | General: dark/light/system theme, text size, reduced interface motion, Enter-to-send and opt-in task notifications. Existing app/menu icon selection. Mac app: Dock visibility, main-window pinning, Quick Ask hotkey and explicit launch at login. Keyboard/window reference and Quick Ask/Rich TUI links. |
| Agent | Identity, local/cloud model selection, sampling, provider timeout, GPU layers, context/reply limits, iteration/tool/time/token budgets, context protection, stale-result pruning, history/context persistence, instructions, helpers and memory. |
| Connections | MCP integrations, grants, tool controls, skills and stored credential replacement/removal. Secret values are not returned by settings/export APIs. |
| Robot & Avatar | Voice/hearing/input/output devices, speech policy, wake phrase, barge behavior, audio processing/context, vision projector and VAD paths; pack, representation, accent, renderer, size/frame rate and existing display controls. |
| Data | Storage usage, settings export/import and conversation/goal/fact export. No automatic deletion policy or full instance restore is implied. Copy workspace/assets separately; task receipts, fact history and credentials are not in this export. |
| Maintenance | Installed version, actual branch/commit/dirty status, read-only upstream comparison and the existing model-free CLI selfcheck. |

Schema-backed edits validate against the runtime's Pydantic settings and send
only changed fields, rejecting stale concurrent edits. App preferences and
scheduler enablement apply without a model reload. Runtime edits require idle
state and use the existing apply/restart path. Enter-to-send applies in the main
chat and Quick Ask composer. Rich TUI retains its terminal interaction.

The login item writes only this app's owned LaunchAgent and only after an
explicit preference change. It requires the installed app in `~/Applications`.
Global shortcuts depend on macOS input-monitoring/accessibility permission.
Notifications depend on permission and an open background window.

Update discovery reads the current branch and compares it with that same branch
in the fixed Agent repository. It does not pull, reset, install or switch branches.
Source installation still uses Git, a UI rebuild and an app restart. A differing
upstream commit can mean this checkout is ahead, behind or diverged.

## CLI/TUI cross-check

| Existing capability | UI equivalent or remaining boundary |
| --- | --- |
| Model/provider/context/sampling/GPU controls | Models and Agent runtime. |
| Tool enablement, grants, helpers and instructions | Customize and Agent settings. |
| Speech/hearing, input/output devices, audio mode, output mode, wake/barge, structured context, VAD/projector | Voice and Audio & perception. |
| Avatar pack/look, output size, renderer and display controls | Avatar library, Avatar runtime, Outputs and Display. |
| Scene/script files, player controls | Animatronics editors and Stage & cues. |
| Selfcheck | Diagnostics. |
| TUI new/clear/copy/sessions/stop | Chat/history/actions plus the preserved Rich TUI surface. |
| Instance paths, bind port, worker/browser/headless startup | Deployment arguments remain CLI choices; storage paths are visible in Data & storage. |
| WAV replay, speech benchmarks, experimental offline fallback | Still developer CLI utilities; this update does not claim full CLI parity. |

JaegerAI's virtual office, media/business workflows, Mac camera/shell supervisor,
Tailscale, foreground-app tracking and cloud-first defaults are not imported.
Embedded browser/checkpoints/diff review and a Pill-Bot stage remain separate
work from this organization/settings change. Jaeger stays the default avatar
and the existing local Gemma policy is unchanged.

## Verification

- Full Python run: **845 passed** before the final small export/Stop/login-item
  regression additions. Final focused service/scene/desktop/control run:
  **108 passed**; the control suite was rerun after the export refinement.
- TypeScript checking, production build and **24 UI unit tests** passed.
- **25 real-server browser tests** passed, including all registered pages at
  1440/1100/700px, real scheduling persistence, settings persistence, credentials,
  scene validation/save/open and the existing avatar replacement stress check.
- Scoped Ruff checks and `git diff --check` passed.
- Tests use temporary instance directories and port 8793. They do not send
  messages, enable a microphone or change settings on the user's port 8791 app.

Headless checks do not verify native Dock/pinning/global-hotkey/login behavior,
live microphone speech or physical rigs. Those still need hands-on validation.
Existing MCP deprecation warnings and the pywhispercpp shutdown warning remain;
rapid renderer navigation can still log disconnects in the separate animation
server. They are not claimed as fixed here.
