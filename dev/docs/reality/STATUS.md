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

The JaegerAI v1.0.5 import is implemented in the Nexus operator app (`docs/robot_operator.md`). The subsequent Mochi import is implemented in `docs/mochi_import.md`: shared server/routes, project settings, pages, launcher and microphone input; explicit Device pack options and live swaps; full body-loop tools and observable activity; generic speech-shape presentation through the animation slot.

Verification: 796 Agent Python tests, 19 UI unit tests and all five browser flows pass. Animation 0.4 passes 190 regular tests and the full 112-look catalog rendering test; the optional hardware module passes 17 tests. Mochi's 14 remaining project tests pass. Existing MCP deprecation warnings and a pywhispercpp destructor warning appear after the otherwise successful Agent run.

Live local Gemma verification used the full registry (107 tools registered; the external TTS tool is hidden while the speech engine owns output). It called `calculate` for `176 * 39 = 6864`, changed from Orbs to Jaeger without replacing the worker, called `get_time`, and recalled the earlier conversation word `cobalt`. Both avatars produced nonzero jaw/wide/round/teeth values during speech. The swap took about 41 seconds on this Mac to prefill the changed persona; subsequent model rounds took around one second. The old body stays visible while this preparation finishes.

The installed development app uses Agent 1.3.0 and animation 0.4.0. Physical hardware has not been driven. Further channel refinements, JP01 deployment and retired Qt features remain separate work.
