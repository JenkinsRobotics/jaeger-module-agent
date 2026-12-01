# JaegerAgent development status — December 1, 2026

The JaegerAI v1.0.5 import is implemented in the Nexus operator app (`docs/robot_operator.md`). The subsequent Mochi import is implemented in `docs/mochi_import.md`: shared server/routes, project settings, pages, launcher and microphone input; explicit Device pack options and live swaps; full body-loop tools and observable activity; generic speech-shape presentation through the animation slot.

Verification: 796 Agent Python tests, 19 UI unit tests and all five browser flows pass. Animation 0.4 passes 190 regular tests and the full 112-look catalog rendering test; the optional hardware module passes 17 tests. Mochi's 14 remaining project tests pass. Existing MCP deprecation warnings and a pywhispercpp destructor warning appear after the otherwise successful Agent run.

Live local Gemma verification used the full registry (107 tools registered; the external TTS tool is hidden while the speech engine owns output). It called `calculate` for `176 * 39 = 6864`, changed from Orbs to Jaeger without replacing the worker, called `get_time`, and recalled the earlier conversation word `cobalt`. Both avatars produced nonzero jaw/wide/round/teeth values during speech. The swap took about 41 seconds on this Mac to prefill the changed persona; subsequent model rounds took around one second. The old body stays visible while this preparation finishes.

The installed development app uses Agent 1.3.0 and animation 0.4.0. Physical hardware has not been driven. Further channel refinements, JP01 deployment and retired Qt features remain separate work.
