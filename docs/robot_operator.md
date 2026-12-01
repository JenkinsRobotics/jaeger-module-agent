# JaegerAgent robot operator — development

JaegerAgent owns one primary robot agent, its tools and optional operator UI.
JaegerAI v1.0.5 (`62e524d15fd41b23af668e2e9b982c768bfa8fe4`) was the
reference for this update. JaegerAI source and release branches are unchanged.
Implementation started from JaegerAgent `dev` at `da26563`.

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

The installer creates a development bundle linked to this checkout and Python
environment. Both original icon designs are included. This is not a signed,
redistributable release. `--destination`, `--state-dir`, and `--port` choose an
independent installation. The bundle can coexist with Jaeger AI.app.

The main interface, menu popover and classic menu use the same service and
primary session. Closing a desktop window hides it; **Quit Jaeger Agent** closes
the desktop and the service it started. Attaching to an already running service
does not transfer ownership of that service. Launch at login is not changed.

The existing windowed **Rich TUI** appearance is available from the menu or
`python -m jaeger_agent.ui.desktop --rich-tui`, and `/?surface=tui` in a browser.
It uses the same service. The older Lilith AI implementation is a separate,
deferred review; this update does not modify that repository.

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
  Nexus-style composer with model, tool, permission and voice shortcuts.
- Expandable activity grouped by request: model rounds, provider-emitted
  reasoning/progress, tool arguments, results, failures and helper events.
  Activity survives reloads and is bounded to 4,000 stored events.
- Tasks and helper receipts, interruption and crash recovery. Interrupted work
  is marked as such on restart; physical actions are never automatically replayed.
- Model/provider selection, context and turn limits, local credential entry.
- This robot: actual host health, installed module versions, audio device list
  and host-supplied capabilities. Empty capability lists mean none are connected.
- Memory fact create/edit/delete; transcript restoration and retained history.
- Actual tool registry with availability, effect and permission metadata;
  per-tool disabling. Skill browsing and personal Markdown instructions.
- Optional MCP Streamable HTTP services, discovery, explicit named tool grants,
  environment-backed tokens and status. Discovery does not authorize execution.
- Existing Kokoro/Whisper voice pipeline, speaker selection and opt-in live
  microphone capture. Voice/model initialization stays on the service main thread.
- Desktop Dock/menu integration, classic menu and Nexus control center; original
  ribbon/shield app designs and ribbon/Pill-Bot menu designs remain selectable.
  Canonical UI assets and source notes live in `ui/public/identity/` and are
  copied into the Python static bundle by Vite.

The composer shortcuts navigate to working controls. There are no placeholder
attachment, terminal or hardware emergency-stop buttons.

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
avatar follows the outgoing PCM amplitude and stops on interruption. This is
mouth-opening animation, not phoneme/vowel lip sync or hardware motion.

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
