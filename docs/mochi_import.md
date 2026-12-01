# Mochi import — December 1, 2026

Development implementation on `dev`; no release-branch merge or tag.

JaegerAgent now owns Mochi's generic launcher, screen server, routes, project settings, editable-file rules, virtual players and React pages. Mochi retains its manifest, packs, assets, scenes and animation binding. Its `run.sh` invokes the shared launcher; the moved copies and their tests have been removed from Mochi.

```sh
python -m jaeger_agent.body.launcher --project /path/to/robot --avatar jaeger/mascot_2d
# A robot with a binding module supplies it explicitly:
python -m jaeger_agent.body.launcher --project /path/to/Mochi --state-dir .mochi --face-binding modules.jaeger_animation
```

Install the desktop/browser extras, the animation module from its `dev` branch (0.4), and the usual voice/hearing modules. Run `python -m playwright install chromium` for live looks rendered without their own visible renderer window. The hardware module is optional; its current display API includes panel rotation and mirroring.

## Shared app surface

The existing Nexus Operator keeps Conversation, Models, Voice, Integrations, Memory, Tools, Skills, Settings, Appearance and the native menus. It also exposes Outputs, Avatar library, Assets, Editors, Perform, System and Display settings through the same HTTP server and shared theme. The robot launcher hosts those project pages and its body-loop conversation with nested model/tool activity. It does not start a second primary runtime. Models/voice for this launcher are selected by its command line; the full Operator retains its richer configuration pages.

Routes are discovered from `jaeger_agent/ui/routes/`; project pages are discovered from `ui/src/robot/pages/*/page.tsx`. A robot's supplied `face` binding owns pack and asset locations. A custom build can add a page folder without modifying the page registry. Pack content never grants tools or permissions.

## Body and speech

`Device` accepts `pack`, `representation`, `width`, `height`, `fps` and `gpu` directly. `swap_body()` prepares the next body, updates its persona and offered moves between turns, and keeps the worker, transcript and permissions. Pack sheets supply persona and manner rules; the engine derives presentation dynamics from the same trait/energy rule as Avatar bundle exports. Local prompt prefill happens during the swap with the same speech-tool schema as a real turn, so it does not consume the next turn's stall timeout. This can take tens of seconds with a large local tool catalog; the UI reports that preparation.

The body loop defaults to the full registered tool set. `--tools short` opts into scoping. General model/tool events now reach its NDJSON/SSE feed, including tool arguments and results, alongside avatar events.

Animation 0.4 adds optional normalized `wide`, `round` and `teeth` fields/controls to `avatar-state/v1` alongside `jaw`. Audio spectrum supplies vowel weights, with voice timing marks overriding lip closure and teeth; these are presentation weights, not a phoneme recognizer. Older jaw-only producers still render. The common body Player drives every supported rig, and Operator uses that Player for presentation without duplicating speaker audio.

## Project isolation and streams

Host/Origin checks apply to every route. Cross-site browser fetches are refused; JSON mutations also require `X-Jaeger-Request: 1`. Settings writes are atomic, and editable paths are checked after symlink resolution. Files stream from disk; hidden/unmounted preview readers disconnect. Virtual players do not replace the primary body, and the hardware adapter reads only that primary body's channel.

Video/audio production and physical display conversion remain in their modules. No new LED/NeoPixel channel protocol is introduced. Physical panel operation, the retired timeline/editor/game features, and deployment to JP01 hardware remain outside this import.

## Verification

Migrated screen/guard/player/editor tests run from `tests/robot_screen` with isolated project fixtures. Agent's full Python suite, UI unit tests and browser flows cover the combined application. Live local Gemma checks verify calculator/time calls, body changes, continued conversation and speech-shape state. The animation suite checks normalized/expiring shapes, timed lip marks, rig loading and pack rendering. See `dev/docs/reality/STATUS.md` for the final run counts.
