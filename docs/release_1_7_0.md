# Jaeger Agent 1.7.0 (December 7, 2026) — realtime contract for apps and bodies

Apps built on the Agent (Jaeger Avatar, Mochi, Jaeger AI) asked for supported
ways to follow a live conversation and to stop patching internals. This adds
them as one small versioned contract, **realtime contract 1.0**, described in
[realtime_contract.md](realtime_contract.md) and held by
`tests/test_realtime_contract.py`, one test per item. Nothing in it is specific
to one app, and an app that uses none of it sees 1.6.2 behaviour.

Also in 1.7.0: the desktop app opens behind a startup splash and shows its
windows only when the agent reports ready, which is after the model is loaded and
the first turn's exact prefix is prefilled; a failed llama.cpp decode reloads the
model instead of leaving every later turn broken; and the agentic corpus
(`scripts/run_corpus.py`, now with the framework prompt and allow-all permissions
like JaegerAI's bench) scores **79/81** on gemma-4-E4B, tying the record
(`benchmark_results/corpus_agent_20261207_prompted.json`).

## What was asked, item by item

| # | Asked | Result |
|---|---|---|
| 1 | One event stream on the audio clock: turn states, voice activity, transcripts, speech start, end and cut point, text per chunk | **Added.** `GET /api/realtime/events`. Partly limited in `quasi` and `full` mode, see below. |
| 2 | Playback position: what is coming out of the speaker | **Added, as an estimate.** `GET /api/realtime/playback`, and `play_at_ms` on every chunk. See below. |
| 3 | Mouth timing marks from a tts part | **Already there, now documented and passed on.** A chunk's `marks` attribute was already carried to the outputs and the avatar. It now also reaches the event stream. |
| 4 | Expression channel, and a feeling per utterance to `synth()` | **Cues added (opt in). Feeling was already there, now documented.** `voice.expression_cues`. |
| 5 | Choose the voice system by setting, `provider:voice`; register a provider | **Added.** `parts.register_provider`, and an installed `tts` module by its name. |
| 6 | Swap the voice without restarting | **Added.** A patch of `voice.voice` alone opens only the voice part. |
| 7 | Resample at the boundary | **Already there, now documented and tested.** No change was needed. |
| 8 | Choose where audio goes; a tap of the output | **Added.** `voice.output` = `device`, `stream`, `none`; `GET /api/realtime/audio`. Device choice was already `voice.output_device`. |
| 9 | Speak text or play a ready buffer through the same mouth | **Added.** `POST /api/speak`. Text was already `/api/read`. |
| 10 | Endpoint listing audio modes, ready or not, and why | **Added.** `GET /api/audio/modes`. |
| 11 | Switch mode without a full restart, else report progress | **Hot switch skipped. Progress and an early refusal added.** See below. |
| 12 | Per-turn timing figures | **Added.** `turn.metrics` events and `GET /api/realtime/metrics`. |
| 13 | `--ui DIR` | **Added**, on the service and the desktop, and kept across an update restart. |
| 14 | A hook to register app routes | **Added.** `routes.register(module)` and `--routes MODULE`. Same `answer` shape, same `Stream`, `File`, `Bytes`. |
| 15 | Per-route request size limit | **Added.** `LIMITS` in a routes module, capped at 64 MB. |
| 16 | Avatar frame stream as a built-in route; render size as a setting | **Stream added. Size was already a setting.** `GET /api/avatar/stream`; `avatar.width`, `avatar.height`. |
| 17 | Capabilities endpoint with a contract version | **Added.** `GET /api/capabilities`. |
| 18 | Keep and document the desktop joining a running service | **Kept, documented, and now tested.** No code change. |

## What was skipped or done less than asked, and why

- **Hot mode switch (11).** The listening mode decides which devices, threads
  and transcriber the engine builds when it loads. Rebuilding those under a
  live conversation could not be tested here (no pyaec and no sound hardware
  on the build machine), so it was left out instead of shipped unproven. A
  mode change still restarts the voice engine, model included. What is new:
  a mode that cannot run on the machine is refused before anything is taken
  down, and `GET /api/audio/modes` reports `status` and `progress` during the
  restart.
- **Playback position is a schedule, not a device reading (2).** The position
  is counted from the moment each chunk is handed to the output. It does not
  read the sound card's sample counter, so it does not know the card's delay.
  `voice.output_latency_ms` is the knob for that. The cut point has the same
  accuracy. No measurement against real hardware was made.
- **Voice activity in the duplex modes (1).** While the agent speaks in
  `quasi` or `full`, the microphone feeds the barge monitor, so a cut is not
  preceded by `user.speech.start`; the cut carries the monitor's reaction time
  instead. `full` mode has no endpoint and sends transcripts without
  `user.speech.start` or `user.speech.end`.
- **Cue timing (4).** A cue lands at the share of the sentence's letters before
  it, the same rule a scene's `on <word>` uses, not at a word timing from the
  voice. A sentence that carries a cue is voiced whole, so its first sound can
  come a little later than a streamed sentence's. The chat text still shows
  the tags as the model wrote them.
- **The project `modules/` overlay (5).** That lookup is in jaeger-os
  (`resolve_slot_module`), not in this repo, and is unchanged. A provider is
  reached by registering it or by its installed module name.
- **A line's own voice from another provider (5).** `synth(text, voice=...)`
  only takes voices of the provider that is open.
- **`stream` and `none` (8)** are the same silent sink. The difference is only
  whether a client plays the tap.
- **Avatar default size (16).** The default stays 512 x 512. 720 x 1280 is one
  app's choice and is set through the setting.
- **Settings pages.** The new settings (`voice.output`,
  `voice.output_latency_ms`, `voice.expression_cues`) are in the schema and
  reachable through `/api/settings/patch`. No page was added for them and the
  bundled UI build was not rebuilt.

## Behaviour that changed for everyone

- **A stopped speaker no longer starts the next chunk.** In 1.6.2, a Stop that
  arrived while one chunk was playing let the chunk that was already waiting
  play to its end. It is now dropped. This is what makes a cut immediate.
- **`/api/permissions*` is answered only by the Agent's own routes.** A module
  put in front of `routes.MODULES` (as Jaeger Avatar does today) still answers
  every other path first, but can no longer answer for the permission routes.
- **Settings files.** `operator.json` gains three voice fields. 1.6.2 refuses
  unknown fields, so a state folder saved by this version does not open in
  1.6.2 without removing them.

A body host built on `jaeger_agent.body` receives the same events from the
engine as `realtime` events on its own channel.

## Not verified

- No run with a real microphone, speaker or echo canceller. The tests use a
  stand-in voice and outputs. Barge-in timing on hardware is unmeasured.
- The motion JPEG form of the avatar stream is untested (Pillow was not
  installed); the default RGB form is tested.
- Read from the code, not confirmed on hardware: in `quasi` and `full` mode the
  service hands the voice to both the duplex device and a `Speaker`, which
  looks like it would play it twice. It was left exactly as in 1.6.2.
- On the build machine 20 older tests fail, and the same 20 fail on a clean
  1.6.2 checkout. Nine are missing packages (croniter, onnxruntime, Pillow);
  the other eleven were not looked into.
