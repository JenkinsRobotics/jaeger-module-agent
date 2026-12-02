# JaegerAgent robot operator — development

JaegerAgent owns one primary robot agent, its tools and optional operator UI.
JaegerAI v1.0.5 (`62e524d15fd41b23af668e2e9b982c768bfa8fe4`) was the
initial reference for this update. The follow-up Nexus audit used v1.0.5 at
`822a3437d4bb908af27959e53a7a5e92ffa0a2b6`. JaegerAI source and release branches are unchanged.
Implementation started from JaegerAgent `dev` at `da26563`.

## Agent space

Open **Agent space → Workspace** for Files, Tasks and Goals. The files are the same
`workspace/` directory used by the primary agent's file tools. Create or edit
text, download outputs, and ask the agent to work on a selected file. Existing
files use revision checks; unsaved edits are retained within the current window.

Tasks share the current conversation and existing primary runtime. Goals keep
step results together without creating a second agent engine. Pause requests
cancellation; **Mark complete** records your review once active steps finish.
Temporary read-only helpers remain governed by the existing helper/tool settings.

[Desktop review and remaining verification](desktop_ui_review_20261201.md).

The agentic sections are followed by **Animatronics**, then **Robot** and
**Avatar**. Animatronics owns the scripted stage, scene library, motion sequences
and bitmap editor. **Scheduled** queues opt-in one-time/cron work on the same
primary agent. **Settings → All settings** provides a searchable index spanning
app, agent, connections, robot/avatar, data and maintenance controls. See the
[control coverage report](operator_controls_20261201.md) for behavior and limits.

## Run

Install the JaegerOS and speech/animation modules from their own repositories
first; these distributions are not all published on PyPI. Use Python 3.11 or
3.12 when including animation. Then, in this repository:

```sh
pip install -e '.[operator,desktop,openai,mcp]'
python -m jaeger_agent.ui                         # browser, port 8791
python -m jaeger_agent.ui.desktop                 # Nexus desktop and menu bar
python scripts/install_desktop.py                # ~/Applications/Jaeger Agent.app
```

A robot app (Mochi, Jaeger Avatar) runs this same desktop from its own folder:

```sh
python -m jaeger_agent.ui.desktop --project . --state-dir .mochi/agent --port 8795 --name Mochi
```

`--project` makes the robot pages show that folder's `avatars/`, `assets/`, `scenes/` and `avatar.toml` panel
settings. A new state folder starts with the project's packs, the avatar its `avatar.toml` names and `--name`;
after that first run Settings owns them (`jaeger_agent/ui/project.py`). `--title` names the windows alone, for an app whose name is not its robot's. Each app needs its own port and state folder.

The installer creates a development bundle linked to this checkout and Python
environment. It requires a framework Python build and Xcode Command Line Tools.
Its native launcher embeds Python under the app's own bundle identity and is
ad-hoc signed for local use; it is not a notarized, redistributable release.
Both original icon designs are included. `--destination`, `--state-dir`, and
`--port` choose an independent installation; `--runtime-python` selects a
different Python environment for the operator service. The bundle can coexist
with Jaeger AI.app. Reopening it brings its window onto the pointer's display,
including when the window was hidden or minimized. Menu readiness checks native
attachment, rather than merely whether a menu object was created.

The main interface, menu popover and classic menu use the same service and
primary session. Closing a desktop window hides it; **Quit Jaeger Agent** closes
the desktop and the service it started. Attaching to an already running service
does not transfer ownership of that service. Launch at login is opt-in through
**Settings → Mac app**; it is not enabled by installation or startup.

The existing windowed **Rich TUI** appearance is available from the menu or
`python -m jaeger_agent.ui.desktop --rich-tui`, and `/?surface=tui` in a browser.
It uses the same service. The older Lilith AI repository remains unchanged.

**Settings → Menu bar → Left-click menu** also offers **Lilith compact**:
the agent portrait, live status, chat/avatar/workspace shortcuts, Settings and
explicit power actions. Classic and Nexus remain available. The preview follows
the unsaved selection; **Save appearance** applies it to the native menu.

**Floating Input** is a separate input launcher that sizes itself to its content. Open it through
Classic's Floating Input item, Nexus's More controls, the compact menu's sparkle
button, or Settings → Keyboard & windows. It supports New chat and Current chat,
shared slash commands and visible model/voice/permission controls, dictation and
voice mode. The textarea expands automatically, without resize or drag handles. A successful
message opens the main chat; dismissing the input preserves its unsent draft.
Retries reuse the newly created conversation, and a stale target is rejected.
While work is running, choose Current chat to queue or steer a follow-up.
Hiding the window releases its dictation recording; voice mode is the shared
agent setting. It never starts another agent. Browser use opens a regular popup window.

Settings → Mac app provides an independent **Floating Input global shortcut**,
off by default. It must differ from Quick Ask's shortcut. macOS Accessibility
or Input Monitoring permission may be required for shortcuts in other apps.
The window follows the invoking display and expands for commands and controls.

Main chat, Quick Ask, Floating Input and Rich TUI share [slash commands](chat_commands.md), with
keyboard completion, input recall, local reports, transcript export and inline
model/voice/tool controls. Type `/help` in any of those windows.

## Configuration and local models

The operator stores settings at `~/.jaeger/agent/operator.json`, facts and
transcripts under that workspace, and API credentials in its credential store.
The settings API returns credential variable names, never stored secret values.
`--state-dir` selects another workspace; embedded hosts retain their existing
workspace binding and runtime API.

New operator configurations use the **existing local Gemma 4 E4B GGUF default**
from `core.policy.DEFAULT_LLM`. Weights are located on disk, not embedded in the
Python wheel. If missing, the UI remains available and reports the missing path;
it does not silently switch to a cloud model or download one. Models can be
selected from installed GGUFs or discovered from an OpenAI-compatible endpoint.
An explicit MLX path uses the existing MLX adapter. Cloud providers remain opt-in.

The local Qwen service used during development was only a smoke-test endpoint.
An OpenAI-compatible localhost endpoint uses the SDK's placeholder credential
without requiring a cloud account. Real cloud credentials are not synthesized.

## Implemented surfaces

- Conversation and avatar side by side, a hide/show avatar control, and the
  Nexus-style composer with inline model, tool, permission and voice menus.
  Replies render Markdown, lists, tables and code; Copy, Read and Edit stay
  inside chat. Edit resends as a new turn and preserves the saved transcript.
- Expandable activity grouped by request: model rounds, provider-emitted
  reasoning/progress, tool arguments, results, failures and helper events.
  Activity survives reloads and is bounded to 4,000 stored events.
- Tasks and helper receipts, interruption and crash recovery. Interrupted work
  is marked as such on restart; physical actions are never automatically replayed.
- Model/provider selection, context and turn limits, local credential entry.
- This robot: actual host health, installed module versions, audio device list
  and host-supplied capabilities. Empty capability lists mean none are connected.
- Memory fact create/edit/delete; transcript restoration and retained history.
- New chat creates an empty conversation with independent model context. The
  searchable history drawer restores earlier conversations; the selected chat
  persists across restarts. Existing history appears as the original chat.
- Actual tool registry with availability, effect and permission metadata;
  per-tool disabling. Skill browsing and personal Markdown instructions.
- Optional MCP Streamable HTTP services, discovery, explicit named tool grants,
  environment-backed tokens and status. Discovery does not authorize execution.
- Existing Kokoro/Whisper voice pipeline, speaker selection and opt-in live
  microphone capture. Voice/model initialization stays on the service main thread.
- Desktop Dock/menu integration, classic menu and Nexus control center; original
  ribbon/shield designs, Pill-Bot status icon and the current avatar remain
  selectable independently of menu layout. Quick Ask opens a compact window
  sharing the same conversation, model, tools and speech controls.
  Its slim navigation rail opens history, a new chat, the main window, This robot
  and Settings. The main conversation can also pop out this chat window.
  Canonical UI assets and source notes live in `ui/public/identity/` and are
  copied into the Python static bundle by Vite.

Chat controls open in-place popovers. Speaking can be muted/unmuted without
unloading the model when voice is already loaded. Provider/model or voice-engine
changes reuse the existing apply/reload path and preserve the composer draft.
Read uses the existing speech and avatar outputs without a model call, tool
execution, scene interpretation, or transcript mutation. Advanced controls are
folded inside compact macOS-style menus. There is no artificial effort setting
or approval mode unsupported by the Agent runtime.

The main screen, popup and Rich TUI share one selected conversation. Changing
selection updates the open windows together; unsent drafts are retained per chat
within each Operator window until that window reloads. A stale window cannot send
into a conversation selected elsewhere. New chat and history selection wait for
active work/helpers to finish. They reuse the loaded model and speech engine.
Saved memory facts remain shared; New chat does not erase those facts.

The shared macOS control treatment in `ui/src/mac-controls.css` applies to
Operator, imported robot pages, Quick Ask and the tray: system typography,
rounded controls, blue selections, translucent popovers, switches and clear
surface contrast. Rich TUI retains its deliberate terminal appearance. The tray
uses native macOS popover material. More controls shows a keyboard focus ring,
without leaving a blue outline after a mouse click.

System readings require the declared `operator`/`desktop` extra (`psutil`). The
menu and device page use a bounded shared sample cache; macOS GPU readings come
from IOAccelerator and thermal state from Foundation. Unsupported readings stay
unknown. This Mac's development environment was missing psutil and is repaired.

### Modular desktop identity

`ui/public/identity/icons.json` registers provider IDs, names, supported slots
(`app`, `menu`) and bundled asset paths. Vite copies it into the shipped Python
bundle. Add a static asset entry to expose another design in Appearance without
editing the picker or native menu. The original ribbon remains the default.
`asset`, `pillbot` and `avatar` providers are allowlisted; selection cannot load
arbitrary code or remote assets. Settings validate IDs against this catalog.

The avatar provider thumbnails the existing public RGB output at most once a
second; native chrome refreshes every 2.5 seconds. This works for vector, video,
bitmap and sprite packs and follows the selected pack. It uses the original
icon until frames exist, and never creates another renderer/agent. This is a
lightweight status thumbnail, not a full-rate avatar animation. Identity assets
and character assets remain in their respective owning folders.

## Avatar integration

Install the animation module's `dev` version with `open_body(pack=...)` support,
including the `jaeger-head` renderer. The app ships Jaeger's visual definitions
exported from JaegerAvatar: **Jaeger 2D** (default), **Jaeger 3D**, and **Jaeger
Screen**. Change the accent and representation in the avatar controls. Set
**Avatar library folder** to the full canonical `avatars/` directory to use other
characters. `scripts/sync_default_avatar.py` reproduces the small default bundle.

Video output is generic to all supported avatars through the same animation
body API. Configure width and height independently for rectangular or square
screens, open the stream viewer, or copy the local stream URL for a hardware
consumer. Streams contain the engine's framed RGB data, not MP4/RTSP. Physical
pixel mapping/network transport stays with the robot's hardware module.

`ui/avatar.py` consumes the animation module's public body/controller API. It
does not copy renderers, edit packs, change persona, or grant tools. The browser
shows the module's renderer directly; a local frame reader keeps the stream
active without decoding it again in WebKit. The separate output viewer and
hardware consumers read that same body's stream. Model activity drives presentation state. When voice is enabled, the
avatar follows the playback clock with Kokoro timed vowel/closure marks and
an acoustic fallback. Interruption stops presentation. The same speech poses
feed vector, sprite and procedural renderers through their existing contracts.

The ongoing JaegerAvatar/Mochi rebuild remains independently owned. Its final
pack/runtime baseline and physical JP01 deployment still need qualification
against the resulting module versions. Versions of animation with only bundle
support report that pack support is required instead of attempting a fallback
renderer. A pack does not require JaegerAI to run.

## Loop comparison and adopted mechanisms

| Area | JaegerAgent retained | JaegerAI strength adopted/adapted |
| --- | --- | --- |
| Primary execution | Existing `JaegerAgent.run_turn`, verification and fast paths | Operator visibility into the running work |
| Inference | Local llama.cpp/Gemma default; MLX and served adapters | Model discovery and configuration UI; no cloud-only routing policy |
| Tools | Existing JaegerOS registry, dispatch and permission checks | Explicit MCP grants and configuration controls |
| Cancellation | Existing interruption and checks before subsequent actions | Shared Stop controls across desktop, chat and tasks |
| Context | Existing token preflight, truncation and artifact storage | v1.0.5 stale-output pruning: retain four recent results and save full older outputs before shortening them |
| Turn bounds | Existing repeated-call and unchanged-read-result backstops | Configurable call/time/token budgets and explicit incomplete outcomes |
| Helpers | One primary retains robot authority | Bounded temporary helpers using the same loop and serialized model; read-only tool subset, no recursive delegation |
| State | Existing host workspace, memory and session APIs | Durable conversation/task receipts and replayable operator activity |
| UI | Shared Nexus shell and app-owned assets | Settings, device, model, integration and desktop controls |

Helper concurrency is a work bound, not extra model copies. Helpers share a
serialized adapter and cannot invoke actuator/write tools. A caller can wait
for the result or inspect `delegate_status` and the Tasks page. Deadlines cancel
cooperative model/read operations; stopping a software turn is not a substitute
for a robot's hardware interlocks or emergency stop.

The virtual office, prepopulated job roster, autonomous business workforce,
cloud-first policy, and AI-specific application engine were not imported.

## Remaining Nexus import review

The earlier statement that the entire JaegerAI import was finished was too
broad. Settings, models, tools, memory, skills, bounded helpers, activity,
operator chat and desktop controls are implemented; these items remain:

| Reference feature | Current disposition |
| --- | --- |
| Pill-Bot stage, face HUD and affect animation | Not yet ported as an optional Avatar pack/Animation adapter. The selectable tray icon is separate from that stage. The approved square Jaeger mascot stays default. |
| Chat attachments/camera/vision input | Not yet present in Operator chat. |
| Checkpoints, embedded browser, artifact/diff review | Not yet imported. Operator conversation history/new-chat navigation is implemented independently. |
| Continuous voice/VAD/barge-in controls | Agent has its existing speech runtime; the full Nexus UX is not imported. |
| Mac camera, memory-release, shell/hotkey actions | Partial device/status UI; AI-specific controls are not claimed as implemented. |
| Loop convergence/oscillation and adaptive budgeting | Needs a separate evidence-based comparison before further changes to the robot loop. |

Two main React trees currently ship: `App.tsx` (the preferred Operator) and
`robot/RobotApp.tsx` (the body launcher's imported screen). The user requested
separate comparison windows before choosing what to combine; consolidation has
not been performed. They are not the two JaegerAI Studio/Nexus implementations.
Quick Ask and the menu are secondary surfaces of the same Operator, not new
agent engines. Avatar's pack workshop and the retained Rich TUI are explicitly
separate tools. Final UI consolidation remains a review decision.

The Nexus review rebuilt the 822a3437 UI and reference Python packages in an
isolated checkout/environment and launched Nexus on 8798. Studio on 8790 does
not show the Pill-Bot stage. The AI release checkout and source were not edited.
The virtual office/roster and autonomous business workforce remain excluded.

## Verification

```sh
python -m pytest -q
ruff check jaeger_agent/ui jaeger_agent/core/runtime.py \
  jaeger_agent/core/helpers.py jaeger_agent/core/integrations.py \
  jaeger_agent/core/runtime_store.py jaeger_agent/loop/budget.py \
  tests/test_robot_operator.py scripts/install_desktop.py
git diff --check
cd ui
npm ci
npm run build
npm test
AGENT_PYTHON=/path/to/python npm run e2e
```

Playwright needs Chromium installed, or `PLAYWRIGHT_CHROMIUM_EXECUTABLE` pointing
to an existing browser. Tests use a temporary workspace and a separate port;
they do not contact a production robot. The optional real MCP transport test
runs a local test server and exercises discovery, grant denial, execution and
reconnection. UI assets are built into `jaeger_agent/ui/static`; Node is not
needed by the installed app.
