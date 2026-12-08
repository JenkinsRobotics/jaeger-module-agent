# Release 1.7.0 — December 7, 2026

Realtime contract 1.0 for apps and bodies, a startup splash that holds the
windows until the agent is warmed and primed, a model reload after a failed
decode, and the agentic corpus at 79/81 on gemma-4-E4B (ties the record). See
[release notes](../../../docs/release_1_7_0.md).

Verification: 1,188 Python tests passed; 3 did not pass in this environment for
missing or mismatched packages (mcp 2.x where the extra pins <2, no mlx_audio).
The 81-case corpus ran end to end with a real local model: 79/81, 0 errors,
median 4.4 s. The splash's watch logic is self-checked
(`python -m jaeger_agent.ui.splash`); the splash window itself was not yet
watched on screen. No real microphone, speaker or echo canceller was used.

# Release 1.6.2 — December 2, 2026

Menu bar status text with a "Needs you" highlight and notification, a per-app
name (Settings → Mac app), and closable scheduled reminders: every scheduled
chat message names its schedule and offers Done and Pause, and the agent marks
a reminder done when the owner confirms it. See
[release notes](../../../docs/release_1_6_2.md).

Verification: 1,112 Python tests and 73 UI tests passed; two MCP transport tests
did not run to a pass here because the `mcp` package is absent from this
environment. A real local model and a real browser page were driven through a
repeating reminder: a message typed while the reminder ran was queued and
answered, "Done… stop reminding me" marked that schedule done, the Done button
closed the second, and nothing fired in the following 70 seconds. The orange
"Needs you" state and its notification are unit-tested only.

# Release 1.6.1 — December 2, 2026

Built-in packaged updates: fixed-repository stable tag discovery, a persisted
installation-extras profile, isolated environment preparation, dependency/import
validation, explicit reinstall, progress/errors, and owned desktop/server restart
with startup rollback. The running version stays visible until restart. Active
and queued work blocks installation and restart. Automatic discovery is daily,
optional, and never installs. Source, managed bundle and project-pin ownership is
preserved. See [release notes and exact qualification](../../../docs/release_1_6_1.md).

Verification: 1,096 Python tests, 71 UI tests, four browser navigation/migration
workflows, production build, updater Ruff and whitespace checks passed. A real
scratch packaged upgrade using the backported updater and local candidate tag
passed Install → native desktop restart → 1.6.1 / Up to date; settings, chats and
memory were identical. Published 1.6.0 itself lacks an Install button and needs
the explicit bootstrap documented in the release notes. Lilith was not modified.

Earlier entries below describe their historical development checkpoints.

# Release candidate 1.6.0 — December 2, 2026

Prepared on `dev-1.6`; package, module discovery and VERSION agree at 1.6.0.
No tag or push has been made. The installed desktop and personal Lilith data
remain unchanged. See [release behavior and limits](../../../docs/release_1_6.md).

Adds durable per-turn checkpoints with explicit recovery, uncertain-action
review and linked continuation receipts; isolated build-helper workspaces with
file diffs, syntax checks and reviewed publication; durable background-helper
returns and bounded parent follow-ups; and sender-scoped Telegram/Discord status,
cancellation, one-time approval and progress controls. A durable delivery outbox
holds ambiguous sends for review and can retry a saved reply without rerunning
the task. New settings and receipt controls are available in the UI.

The existing shared board, OEE, optional inline activity, messaging setup,
Home Assistant integration and personal-instance migration are included. The
runtime, checkpoints, helper files, helper returns, remote controls and delivery
modules remain separate; no second agent engine was introduced.

Verification: 1,073 Python tests, 66 UI unit tests and 20 browser workflows passed.
The clean wheel was inspected for current UI assets and absence of bytecode;
61 runtime/recovery/messaging tests passed from its isolated installation.
Changed-file Ruff, production build/typecheck and whitespace checks passed.
Nine real local-model cases passed in a temporary instance: startup, research
with file readback, research delegation, build-helper review/publication,
schedule creation, scheduled execution, Kanban delivery with review, bounded
goal cadence and public documentation fetching. The model was the installed
Gemma 4 E4B Q4_K_M, with an 8,192-token test context. These results qualify the
recorded workflows, not arbitrary model behavior.

Live Telegram/Discord checks were explicitly deferred by the user: the checked
Agent and Lilith installations had no configured bots or credentials. No real
messages or physical device actions were sent. Existing pywhispercpp destructor,
MCP deprecation, duplicate-ZIP test-fixture and Vite bundle advisories remain.

# Development 1.6 — December 2, 2026

On `dev-1.6`, based on the 1.5.1 release: optional inline chat activity, a unified
work board with source filters, measured Agent OEE, human result reviews, fair
idle admission and explicit automatic card pickup. The Activity panel remains
available. Scheduled work includes a weekly skill-review draft. Runtime, work
aggregation, admission, metrics and UI detail controls remain separate modules.
See [behavior, metric definitions and boundaries](../../../docs/agent_work_observability.md).

The branch began at 1.5.1 and is now prepared as the 1.6.0 candidate described
above. It is not a new tag or a deployment to JaegerAI. Deterministic runtime, API and
browser tests cover the new behavior; no new physical robot or microphone
qualification is claimed.

Verification: 1,030 Python tests, 64 UI unit tests and 19 browser tests passed;
the final shared-work reconciliation check passed in the 48-test work suite.
The production UI build, changed-file Ruff and `git diff --check` also passed.

A follow-up adds a compact current-work strip to Agent space and OEE, separating
Working, Standing by, queued work, human waits and Offline. It shows the active
task and queue/helper counts and replaces stale status with Connection lost on
refresh failure. Checks passed: 55 focused backend tests, 66 UI tests and 15
browser tests including desktop and phone widths.

Messaging now has native Telegram notifications and two-way text chat, Discord
DM/mention input and notifications, and setup/credential controls alongside the
existing Home Assistant adapter. Incoming work uses the primary queue, isolated
histories and observable Messaging receipts; tools require explicit opt-in and
desktop task approval. Listener state, pending counts and delivery failures are
visible. Stop interrupts the active remote session. Startup/shutdown races and
duplicate-listener behavior have regression coverage.

Updates now checks stable release tags independently of an unpublished branch.
A legacy personal-install migration panel prepares a separate data copy with
conversation import and disabled automation/listeners. A temporary copy of the
actual Lilith instance loaded three saved conversations and HAL 9000 in the new
Operator; the missing saved model path was reported and original settings were
unchanged. This is data migration plus manual installation, not an automatic
replacement of the personal app. See [setup, behavior and migration limits](../../../docs/messaging_personal_upgrade.md).

Final messaging/migration checks: 1,055 Python tests, 66 UI unit tests and 10
browser workflows passed; production build/typecheck, changed-file Ruff and
whitespace checks passed. Discord SDK 2.7.1 passed an isolated client/intent/
shutdown check. Transport delivery uses mocks: no real messages or Home Assistant
device operations were performed. The existing pywhispercpp destructor warning,
MCP deprecation warnings and Vite bundle-size advisory remain. The installed
desktop and personal Lilith installation have not been replaced.

# Release 1.5.1 — December 2, 2026

Adds to 1.5.0: a robot app can run the full desktop from its own folder
(`python -m jaeger_agent.ui.desktop --project DIR`, with `--name` for the robot
and `--title` for the windows; `jaeger_agent/ui/project.py`, `docs/robot_operator.md`).
Mochi and Jaeger Avatar start this way in place of the body launcher. The
JaegerOS pin and companion releases are those of 1.5.0. The project option was
run on Mochi and Jaeger Avatar: both opened, loaded the model wearing their own
pack, and Mochi answered a typed line. Voice, the hardware panel page and
display windows were not exercised through a project.

# Release 1.5.0 — December 2, 2026

Release CI follow-up: use the supported macOS 15 runner; GitHub cancelled
the macOS 14 jobs before execution because that runner configuration is no longer
supported. Runtime/package contents and the published version tag are unchanged.

Publishes the accumulated desktop and primary-runtime work on `master`, with
package, release marker and module-discovery versions aligned at 1.5.0. The
existing conversation, activity, agent workspace, integration, avatar, menu-bar
and floating-input features are retained. This is a source/package release;
it does not claim a signed or notarized macOS installer.

Release checks passed 1,014 Python tests. The changed-file Ruff gate was repaired,
and shared test fixtures are explicitly available in the installed-package test
mode without adding the source package to Python's import path. Release wheels
were built and inspected for required resources and absence of bytecode.
JaegerOS is pinned in CI to the tested commit documented in README.

Companion releases: Animation 0.8.0, Kokoro TTS 0.16.0, Whisper STT 0.15.0 and
Hardware 0.2.0. Omni training work is excluded. The capability limitations and
live-device qualification boundaries below still apply.

# Whole avatars, desktop Deep Think and instance recovery — December 1, 2026

Avatar activation now composes the selected profile, traits, preferred voice and
appearance together over the host's standing configuration. Temporary selection
and startup defaults are separate, including the profile within a pack. The
character-facing name follows that profile; conversations, memory, credentials,
model selection and permissions remain instance-owned. Persona-only packs work.

Agent space → Proposals now uses the existing staged Deep Think runner through
the primary worker: saved planning checkpoint, execution, request-specific receipt
verification, a bounded informed retry, cancellation and optional idle scheduling.
Model overrides restore the chat model afterwards. This is skill-work automation,
not neural-weight training or full deep sleep.

Settings → Data controls supports validated instance ZIP backup/import and restore
on next launch, with a retained recovery copy and paused automation. SQLite
snapshots are consistent; external model/avatar libraries remain references.
Credentials are optional. Home Assistant and fal.ai use scoped native adapters in
the existing integration browser and permission system, disabled initially.

The native desktop now supervises its own backend process. Unexpected exit
recovers the settings/chat service without restarting inference or replaying work;
restarts are bounded. Separately owned backends remain under their host's control.
The reported disconnect was recovered, but its original exit cause was not logged.

Validation: the full Python suite passed 1,013 tests; an additional real-subprocess
failure/recovery test passed, as did archive checks after final validation changes.
62 UI unit tests and 25 distinct real-server browser workflows passed across this
pass (including character profiles, integration configuration, archive lifecycle
and Deep Think settings). Production build/typecheck, focused Ruff and diff checks
passed. Desktop/narrow layouts were inspected. No live Home Assistant device,
paid fal generation or perceptual voice-quality test was performed.

Implementation is split between focused archive, avatar-selection, Deep Think,
transport and process-supervision modules. See
[behavior and limits](../../../docs/desktop_avatar_deepthink.md).

# Portrait library and standalone Character page — December 1, 2026

Character is now a first-class Avatar sidebar page alongside Avatar library,
Pack demo and Assets. The picker, library cards/list rows and reloads share the
selected character. Existing editors and per-pack drafts remain intact. Character
editing modules now live in their own page folder; catalog and activation state
are shared through a focused hook.

The grid uses portrait cards with authored role/traits, revision, appearance count,
active state, Activate and Open character. Activation uses the existing saved
avatar path. List view, filters, sorting and Details remain available. Cards keep
the shared Mac surfaces and blue accent; no canonical pack data was changed.

Validation: 19 pack/authoring Python checks, 62 UI unit tests, six real-server
character browser workflows, production build/typecheck, Ruff and diff checks.
Desktop/narrow and dark/light card layouts were inspected against the 58-pack
library. Browser tests edit temporary packs only.

# Avatar character workspace — December 1, 2026

The Avatar library now exposes **Open character** from cards and list rows, with
Overview, Character, Traits, Looks & controls, Assets and Pack settings panels.
It edits canonical avatar/v1 identity, narrative, voice preferences, grouped traits
and advanced appearance data, using the animation module's existing reader and
players. Activation is explicit and persisted; reloading the same avatar reloads
its saved definition. Persona-only packs remain listed, and disabled avatars are
not incorrectly marked active.

Persona application is a separate action through existing chat configuration;
visual activation does not change Operator's conversation or permissions. Saves
validate isolated drafts, retain source snapshots and assets, keep a manifest
backup and reject stale revisions. Drafts survive section navigation. Editing,
preview controls, transport, persistence and layout are separate modules.
Verified: 80 focused screen/pack checks (including 12 authoring regressions),
62 UI unit tests, four real-server browser scenarios, production build/typecheck,
Ruff and diff checks. All 58 canonical packs pass the character-field check.
Desktop and narrow layouts were inspected. No live voice-quality claim is made.
See [character workspace](../../../docs/avatar_character_workspace.md).

# Floating Input simplification — December 1, 2026

Removed the Commands, Open chat and Shortcuts row from Floating Input, along
with its idle status caption. The resting popup is now about 116px tall and
contains the message/target row and shared chat controls. Active work and errors
remain visible when relevant; typed slash commands still work. Four focused
browser scenarios, three native/settings tests, build/typecheck and diff checks
passed. Desktop and narrow light/dark layouts were inspected.

# Compact menu and Floating Input — December 1, 2026

The macOS menu has a third, additive **Lilith compact** layout: agent portrait,
live state, chat/avatar/workspace shortcuts, Settings and explicit power actions.
Classic and Nexus remain selectable; unsaved menu choices update their previews.
The default remains Nexus. The original Lilith repository is unchanged.

Floating Input is a separate native window and browser surface, using the same
primary agent. It creates or targets saved conversations, queues/steers follow-ups,
shares slash commands, and hands accepted messages into main chat. Failed sends
retain drafts and reuse newly created conversations. Visible shared controls
provide model selection, permissions, attachments/tools, speaking, dictation and
voice mode. Voice mode selects the intended conversation before enabling the
microphone; hiding the input cancels only the dictation it owns. The input grows
with its contents, has no drag/resize handles, and keeps its bottom screen offset
when inline controls open and close. Quick Ask remains separate.

A separate global shortcut is configurable in Mac app settings, off by default;
validation prevents colliding with Quick Ask. Native presentation, web behavior,
conversation handoff and menu presentation are separate modules. No additional
agent engine, renderer or runtime permission path was added.

Verified: 60 focused Python checks, 61 UI unit checks, 14 browser scenarios,
production build/typecheck, Ruff and diff checks. Browser checks cover both
color themes, 720/390px layouts, drafts, session selection, inline controls,
voice/dictation request wiring and cleanup. Native tray click, floating window
and model picker were visually checked. This pass does not qualify audio-device
quality or global shortcuts without the required macOS permissions.

# Native menu and window recovery — December 1, 2026

The development macOS bundle now has a native, ad-hoc-signed executable that
embeds Python under the Jaeger Agent bundle identity. The previous shell launcher
re-executed a copied Python binary; on this Mac its menu item repeatedly failed
to attach despite reporting `visible=True`. The rebuilt bundle displayed its
own icon and working control-center popover across two launches.

Reopen restores hidden/minimized windows on the invoking display. Desktop
delegate handlers are retained when pywebview creates additional windows, and
menu health checks actual view attachment rather than object existence.
Window activation is isolated in `ui/native_window.py`; inference still belongs
to the existing operator service. The installer accepts a separate runtime
Python and requires framework Python plus Xcode Command Line Tools.

Verified: 28 focused tests, including compiling/signing a temporary app and
running its executable; native click, close/reopen and minimize/reopen checks;
local Gemma ready with no queued work; Ruff and diff checks. This remains a
development-linked bundle, not a notarized or redistributable release.

# Core JaegerAI import completion — December 1, 2026

Pill-Bot remains a separate avatar pack and Jaeger/local Gemma remain defaults.
The audit's three priority findings are now resolved: model/plugin/identity/
diagnostic paths use standalone services or host callbacks; terminal and model
download requests have exact-argument desktop approval; body sessions use the
standard shell/chat/activity components through existing worker contracts.

Settings and tools share local model discovery, registered folders, basic GGUF
header checks and cancellable atomic downloads. Plugin inventory retains
manifest requirements and installed messaging modules, without claiming that
installed modules are connected. New chat switches the existing body worker to
a fresh session, retains its avatar, and only clears the UI after success.

Verification: 975 Python tests, 56 UI unit tests, 27 distinct browser scenarios,
production build/typecheck, Ruff on changed Python files and diff checks passed.
Desktop/390px screenshots were reviewed. Upstream Whisper teardown and MCP
API-deprecation warnings remain; no physical robot qualification is claimed.

This closes the core import pass, not the entire parity backlog or deployment/
physical qualification. The updated `docs/jaeger_ai_parity_review_20261201.md`
records remaining channel ingress, resource, research/learning, continuous voice
and device work. Optional host-coupled tools remain explicitly tracked.

# Pill-Bot avatar import — December 1, 2026

Pill-Bot is now a separately selectable bundled avatar pack. It includes the
Nexus shaded capsule in Obsidian, Pearl and Ceramic, plus face-only screen output,
with five-vowel animation, emotion/gaze, waveform, clock and appearance actions.
The original license/source snapshots and pack-owned geometry/palette travel
with the pack. JaegerAnimation >=0.7 supplies the renderer through the existing
avatar stream; Jaeger remains the default, and no JaegerAI runtime is required.

The full capsule is the reference's simulated 3D Canvas rendering, not a mesh.
The screen look appears in the LED filter. Browser verification switched the
bundled pack in chat, changed to 64×64 Screen, persisted it across reload and
restored Jaeger. Four live renderer variants, speech controls and Stop passed.
The subsequent completion pass above closes the standalone-tool, approval and
body-shell findings; broader parity gaps remain in `docs/jaeger_ai_parity_review_20261201.md`.

# Shared chat commands — December 1, 2026

Main chat, Quick Ask and Rich TUI now share 26 slash commands, keyboard
completion, input recall and local command results. Commands use the existing
primary runtime APIs; unknown commands never silently become prompts. Inline
model/voice/tool/permission controls, queue/steer preferences, saved conversation
selection, status/usage reports and Markdown export are available in all three
windows. Settings lists the same command catalogue. The initial conversation
load also preserves a draft typed while connecting.

Clear only hides transcript rows in the current window; New creates a separate
saved conversation. Export includes every saved exchange in the selected chat,
with explicit session/origin checks and no helper transcript access. The normal
100-row chat response stays bounded. Storage, export routing, command execution,
completion, reports and presentation remain separate modules.

Verification: 59 targeted Python tests, 55 UI unit tests, production build and
30 browser regressions passed. After the full-history export and native navigation
refinements, all ten command browser scenarios passed. Checks include 601 saved exchanges,
unknown commands, IME input, stale sessions, preserving drafts, cross-window
preferences, inline controls and desktop/390px layouts. The native app was
restarted; settings, selected conversation, conversation list and saved history
were unchanged, and its native menu initialized with a visible icon. Live
command-menu and status checks used no model turn. Native save-dialog interaction
was not exercised; browser Markdown downloads were verified.

See [chat commands](../../../docs/chat_commands.md) for behavior and remaining
terminal differences. Undo/retry with context rewind and live instance switching remain unimplemented.
Model downloads are now available in Settings and through the guarded tool; no
new slash-download command was added. This does not resolve the separate
JaegerAI parity gaps below. Work remains in Jaeger Agent on `dev`.

# JaegerAI parity review — December 1, 2026

Compared Agent `42b697f` with published JaegerAI v1.0.5 source `822a3437d`.
The desktop is ready on local Gemma, but import/release completion is not
claimed. The audit reproduced a standalone `list_models` import failure and
a terminal permission request denied without reaching desktop approval. It
also confirmed that the second body UI and optional full Pill-Bot stage remain
unconsolidated/unimported, respectively. No runtime code or settings changed.

See `docs/jaeger_ai_parity_review_20261201.md` for evidence, backend feature gaps,
intentional differences and remaining device/deployment qualification. CLI
selfcheck passed 19 checks; these checks do not catch the reproduced execution
gaps. External integrations are implemented but none are configured on this
instance, so they were not live-qualified by this review.

# Agent profile icon — December 1, 2026

The bottom sidebar profile and its menu now represent the agent independently
of the app header and Dock branding. Current avatar uses an existing rendered
frame, then the pack-owned portrait, then the agent's initials. Settings →
Identity can instead assign a fixed portrait from the avatar library. The
choice persists and applies without restarting the primary runtime; avatar
changes notify the other open windows. Main and Quick Ask use the same component.

Icons never start another renderer. The existing thumbnail adapter now ignores
the animation stream's empty startup heartbeats and incomplete RGB frames.
Avatar assets remain in their packs, with no copied character assets or renderer.

Verification: production build, three targeted backend tests and four browser
scenarios passed, with the two identity scenarios rerun after final refinements.
Checks cover independent app/menu branding, persistence without restarting,
current-avatar changes, fixed portraits, missing images, frame fallback and the
390px layout. The actual Jaeger rendered face and expanded sidebar were visually
checked against the running app. Existing settings and conversation selection
were preserved during the desktop relaunch.

# Activity, chat steering and integration browser — December 1, 2026

Plugins & integrations now defaults to a compact list, with a saved card-view
option, search, configured/available filters and a details inspector. Connection
status, enabled state and granted tools are separate. Configuration, credentials,
discovery and explicit grants stay in the current Customize or Settings section;
existing save-conflict protection remains. Narrow windows retain readable names
and open configuration through the selected row.

Activity records stable execution IDs, arguments, original bounded results,
duration, command output/exit codes and safe before/after diffs for built-in file
tools. The UI groups work by turn, supports filters and copy controls, and keeps
helper events associated with their original conversation. This is passive
observation of the existing loop. Older events have no retroactive file diffs;
arbitrary shell file changes are not inferred, and command output appears when
the tool returns. Large, binary, restricted or redacted previews are identified.

Chat shows the current tool or model/voice phase, file-change summaries and an
editable follow-up queue. Steering enters the current turn at a model boundary;
if that boundary has passed, the message remains a normal queued follow-up. A
receipt consumes the queued copy exactly once. Stop cancels pending work and
steering. This preserves the TUI's plain steering behavior. Composer, work status,
activity rendering and queue operations live in focused modules; App composes them.

The concurrent Outputs and chat-tab edits were reviewed together. Display windows
now report browser open/closed state during the page's lifetime, surface window
errors, use distinct native-compatible IDs, and reveal details on creation. Panel
configuration no longer claims a live physical driver. Dictation and file uploads
append to the latest draft even when the user types while they are loading.

Verification: the final 955-test Python suite and 36 UI unit tests passed. The full
browser regression passed 53 scenarios, followed by 12 focused scenarios covering
the final narrow layouts, Outputs failures and dictation preservation. Production
build, Ruff checks for the new backend modules and git diff checks passed. Desktop
and 390px layouts were visually reviewed. The native app relaunched and the local
Gemma run produced correlated get_time evidence, completed a queued follow-up
once, applied steering to the current turn and emptied its queue. The temporary
verification conversation was removed; the selected conversation, history,
conversation list and settings were preserved. The earlier live attempt stopped
before submission because the other developer had opened a new tab.

# Menu previews and host monitoring — December 1, 2026

Menu bar settings now preview the selected icon and Classic/control-center layout
before saving. The preview cannot start, stop or navigate the agent. Saving still
applies appearance through the existing service. Native startup installs a visible
fallback icon immediately and retries attachment after WebKit loads; the Settings
page reports the native bridge status and installation failures go to desktop.log.

This robot separates Monitor, Hardware and Software & runtime. CPU/GPU/RAM/storage
cards show real sampled trends; swap, thermal, uptime, load, process usage, audio
devices, robot capabilities and installed modules retain their distinct meanings.
Unavailable readings stay unavailable. Memory pressure is an estimate, not a new
governor. Inventory collection and dashboard components live in separate modules.

The accompanying display-window updates reuse the avatar controls and voice-mode
contract, with optional startup restoration and saved placement. Invalid saved
dimensions cannot prevent desktop startup. No additional agent loop is created.

Verification: 91 targeted Python checks, 29 UI unit checks and the production
build passed. The full browser run passed 47 scenarios; the remaining scenario
passed after updating its layout expectations and isolating the menu test's saved
preferences. All three affected browser scenarios passed together. Desktop and
390px layouts were inspected. The native app was relaunched: its status item
reported visible with an image, and local Gemma returned ready with settings and
conversation history unchanged. One old shell stalled during shutdown after its
service stopped and required termination; general shutdown reliability remains a
separate issue from the verified menu initialization fix.

# Categorized tool inventory — December 1, 2026

Tools now uses compact, expandable category lists with name/description/category
search, access and state filters, visible/total counts and individual switches.
Groups derive from the existing agent tool bundles; unknown tools remain visible.
The catalogue preserves permission metadata, labels unclassified access explicitly
and deduplicates runtime helper overrides in the same order as the primary runtime.
Global and read-only restrictions retain the operator's individual tool preferences.
The shared page stays within Settings when opened there and keeps the macOS theme.

Verification: 65 targeted Python checks, 29 UI unit checks, nine browser checks
(including Settings navigation, saved-switch behavior and narrow-window layout),
and the production build passed. Save/reload browser checks use an isolated fixture;
no live model configuration or external tool grants were changed.

# Settings navigation continuity — December 1, 2026

Settings controls now retain the Settings sidebar and navigation context.
Autonomy and schedules no longer share route IDs with their operational
sections; hardware, avatar packs, outputs and capability links reuse their
existing controls within Settings. Switching via the main rail still changes
sections intentionally. Shared content preserves the existing macOS layout.

The avatar Pack demo changes in cdd3282 were reviewed alongside this correction,
including file previews, player cleanup, hidden-file access and late-response
handling. The combined UI regression passed 42 browser tests, 28 UI unit tests
and 49 targeted backend/packaging/desktop tests. Focused navigation and layout
checks also cover previewing an avatar inside Settings without changing the
robot's avatar. The production UI bundle is rebuilt from the combined source.

# Settings and integration standardization — December 1, 2026

Jaeger Agent now has editable integration cards for Aether Studio/CAD, Discord,
Slack, REA, Minecraft/Mindcraft, Blender, Resolve and custom MCP. HTTP/stdio
connections have explicit tool grants, credential references and connection
checks. Discord/Slack provide outbound bot messages to allowed channel IDs;
incoming channel listeners and the Minecraft host are not bundled. Saving
connections preserves the model/conversation and rejects stale edits.

Settings adds Permissions & safety, Autonomy & limits and Models & embodiment,
retaining existing models, memory, tools, skills, native app and avatar controls.
External integration tools now consult the host permission policy. The desktop
supports one-action approvals with cancellation/expiry, while helpers and
hardware retain their existing restrictions. Modules separate configuration,
transports, approval state, HTTP routes and UI cards.

Quality verification: 920 full-suite Python checks, 87 targeted checks after
final discovery/revocation changes, 26 UI unit tests, 39 browser checks, production
build and all eight real local Gemma acceptance tasks passed. Avatar gallery/list
and About changes in 803f16f were included. No real channel messages or physical
actuation were performed. See the [settings integration review](../../../docs/settings_integration_review_20261201.md)
for reference coverage, limits and evidence. All work remains in Agent/dev.

# Agent space work views and bounded autonomy — December 1, 2026

Agent space now exposes the existing Kanban board in board/list and
Today/Inbox/Next/Waiting views, structured project intake, a dedicated Sub-agents
view, opt-in goal cadence and the existing Deep Think proposal queue. Assigned
work uses the primary queue and produces reviewable receipts. The Settings
Capability map points to backend controls and labels incomplete integrations.
The existing macOS design, local model policy and single primary loop remain.

Cadence is disabled by default and requires per-goal opt-in. Cooldowns, hourly
budgets, review limits, idle/microphone/scene gates and failure holds are enforced.
The full AutoDream/training/rollback and deep-sleep cycles remain unfinished;
the UI makes those boundaries visible. See the
[work review](../../../docs/agent_space_work_review_20261201.md) for behavior,
module boundaries and verification. Work stays in Jaeger Agent on `dev`.

# Core and capability quality review — December 1, 2026

The agent loop, multimodal engine, operator service and main UI now delegate to
focused modules while retaining their existing public APIs and shared state.
Runtime read-only admission handles newly loaded tools; schedule failures remain
retryable; skill discovery hides archives; skill packaging/benchmarks validate
paths and scores. Legacy controls that called JaegerAI are no longer advertised.

Local Gemma acceptance exercised research, file write/readback, helper creation,
schedule creation and primary-queue dispatch in a temporary instance. Standalone
deep sleep, a complete automatic skill training/rollback workflow and physical
robot qualification remain incomplete. See the
[quality review](../../../docs/core_quality_review_20261201.md) for the module
map, evidence and remaining limits. Work remains in Jaeger Agent on `dev`.

# Operator organization, Animatronics and settings — December 1, 2026

The main Operator now separates Chat, Agent space, Scheduled and Customize
from Animatronics, Robot and Avatar. Searchable Settings exposes app/native
preferences, the existing model/agent/audio controls, credentials, data export,
upstream comparison and CLI selfcheck. Scheduled work uses the primary queue
and is opt-in. Animatronics provides scene saving, validation, scripted playback,
human cues and the existing motion/bitmap editors.

The previous Agent-space review commit was `de8afa1`, also in this repository
on `dev`. JaegerAI remains a read-only reference. Full CLI parity, UI host
consolidation and native/hardware qualification are not claimed. See the
[control coverage report](../../../docs/operator_controls_20261201.md) for
implemented behavior, checks and remaining boundaries.

# Agent space and desktop quality review — December 1, 2026

Agent → Workspace now exposes the actual working folder, editable text files,
recent task/helper receipts and persistent goals. Goal steps run on the existing
primary queue; pausing requests cancellation and completion remains explicit.
Tasks & helpers reuses the same workspace view. File revisions prevent stale
edits from overwriting agent work, and drafts survive navigation in a window.

The desktop review fixes active-tab closing, voice-session deletion ordering,
misleading read-only labels, chat drop targets, avatar action routing and renderer
handoff, dictation lifecycle, menu placement/focus and bounded attachments.
Native titlebar gestures, human microphone speech and rigged 3D framing still
need manual verification. See [the review](../../../docs/desktop_ui_review_20261201.md)
for evidence and remaining limitations. Validation: 831 Python tests, 24 UI
unit tests, production build and 20 browser tests. JaegerAI was not modified.

# Conversations and the compact chat window — December 1, 2026

New chat now creates a separate saved conversation and empty model context,
preserving the old transcript. The selected conversation survives restart;
the main screen, popup and Rich TUI share that selection. A searchable history
drawer reopens earlier chats. Drafts are retained per chat within each open
Operator window; stale-window submissions and switches during work are rejected.
Switching chats reuses the loaded runtime/model/voice without a warmup turn.

The popup has a slim left rail, collapsible history, a quieter title/status row,
and a single chat surface with the existing inline model/voice/tool controls.
It retains the shared blue macOS materials. Native shortcuts open the existing
main window's robot/settings pages. The main chat can also open the popup.

Validation: 806 Python tests and 21 UI tests passed. Eight real-server browser
flows passed, including independent chats, restoring drafts, multiple windows,
history search, Escape/focus restoration and narrow layouts. Existing MCP
deprecation and pywhispercpp shutdown warnings remain.

# Inline chat and modular desktop chrome — December 1, 2026

Operator chat now uses Nexus Markdown formatting and Copy/Edit/Read actions,
with model, voice, tool and permission controls in the conversation. Quick Ask
opens a compact native window sharing that same session. Speech toggles retain
the loaded voice/model; manual Read bypasses inference and transcript writes.
The shared macOS styling covers settings, imported pages, composer and popovers,
with the approved blue tray contrast. Pointer clicks on More controls do not
leave a keyboard focus outline.

Desktop identity is registry-driven: original ribbon (default), shield,
Pill-Bot status drawing, and the current avatar's existing video stream.
Menu icon, application icon and menu layout are independent. No extra renderer
or agent is launched for an icon. CPU/RAM/swap and available Mac GPU/thermal
readings are cached and shared; the missing desktop psutil dependency is fixed.
The native menu attaches after Cocoa's window/delegate setup. HTTP request
queues accommodate simultaneous main/menu/Quick Ask startup and renderer assets.

Validation: 802 Python tests, 21 UI tests and seven real-server browser flows
passed. Live local Gemma speech off/on retained the model; Read completed without
adding conversation turns. Native Quick Ask opened with the saved conversation,
and CPU/GPU/RAM/swap readings were inspected. Existing MCP deprecation and
pywhispercpp destructor warnings remain. See `docs/robot_operator.md` for the
Nexus audit: full import/consolidation is **not** finished. The user is comparing
the Operator and imported RobotApp before deciding how to consolidate them.

# Jaeger square performances — December 1, 2026

The default visual bundle now includes Jaeger's ten square-layout vector
performances, adapted from Mochi's preserved rectangle-layout recreations.
The eyes keep their large shapes and the mouth uses the extra space below them.
2D, 3D and face-only output share the asset. The animation 0.6 renderer exposes
named actions, replacement/Stop and live speech priority. The agent loop and
local Gemma default are unchanged. Mochi stays a separate pack in the library.
The bundle also carries eight expression presets, including heart and star
eyes, plus six colour modes. Animation interprets these pack-defined actions
in all three views, preserving live mouth motion during expression effects.

# Lip sync on the playback clock — December 1, 2026

Version 1.4.0 feeds the operator avatar as an engine audio output immediately
after the configured Speaker accepts each chunk. Synthesis events no longer
start the mouth early; the animation worker receives that chunk's monotonic
start time. Speech completion waits for presentation; interruption stops both.
The primary agent loop and local-model defaults are unchanged.

The default Jaeger pack now includes its own JSON rig asset, with geometry,
eye controls, palette and vowel mouth poses, exported from JaegerAvatar. The
sync script copies and hashes that asset. The avatar extra requires Animation
0.5; voice extras require Kokoro 0.15 for timed vowels as well as p/f closures.
Sprite/bitmap/procedural assets stay in their owning packs. Jaeger pack v0.5
adds smooth vector oval, happy, sad, angry, sleepy, surprised, heart/love and
evil expressions. Its accent also tints the face and subtle glow. The updated
native desktop was relaunched and inspected with the new open-eye default.

Validation: 797 Agent tests passed. A live local Gemma/Kokoro turn drove
all five vowel poses, p/f closures and returned to rest, with no avatar error.
The installed desktop window and its pack-based avatar were inspected.

# JaegerAgent development status — December 1, 2026

The initial JaegerAI v1.0.5 subset is implemented in the Nexus operator app (`docs/robot_operator.md`); the Nexus follow-up audit below in that document records remaining gaps. This is not full JaegerAI feature parity. The subsequent Mochi import is implemented in `docs/mochi_import.md`: shared server/routes, project settings, pages, launcher and microphone input; explicit Device pack options and live swaps; full body-loop tools and observable activity; generic speech-shape presentation through the animation slot.

Verification: 796 Agent Python tests, 19 UI unit tests and all five browser flows pass. Animation 0.4 passes 190 regular tests and the full 112-look catalog rendering test; the optional hardware module passes 17 tests. Mochi's 14 remaining project tests pass. Existing MCP deprecation warnings and a pywhispercpp destructor warning appear after the otherwise successful Agent run.

Live local Gemma verification used the full registry (107 tools registered; the external TTS tool is hidden while the speech engine owns output). It called `calculate` for `176 * 39 = 6864`, changed from Orbs to Jaeger without replacing the worker, called `get_time`, and recalled the earlier conversation word `cobalt`. Both avatars produced nonzero jaw/wide/round/teeth values during speech. The swap took about 41 seconds on this Mac to prefill the changed persona; subsequent model rounds took around one second. The old body stays visible while this preparation finishes.

The installed development app uses Agent 1.3.0 and animation 0.4.0. Physical hardware has not been driven. Further channel refinements, JP01 deployment and retired Qt features remain separate work.
