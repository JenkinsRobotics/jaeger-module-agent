# Realtime contract 1.0

What an app or a body built on Jaeger Agent (an avatar, a robot, a recorder)
may rely on to follow and drive a live conversation. Nothing here is specific
to one app. Ask `GET /api/capabilities` first: it names the contract version
and the parts this build has.

- **Version.** `contract` is `major.minor`. A minor version only adds: new
  event types, new fields, new states. Ignore what you do not know. A change
  that breaks a reader raises the major version.
- **Guard.** Every route below, and every route an app adds, is behind the
  same checks as the rest of the server: it answers only to its own loopback
  address and its own page's origin, and a `POST` must carry
  `X-Jaeger-Request: 1` and `Content-Type: application/json`.
- **Opt in.** An app that uses none of this sees 1.6.2 behaviour. The pages'
  `/events` stream carries no realtime events.

## The clock

Every time is `t_ms`: milliseconds on one monotonic clock that starts with the
service and never goes back, also across a restart of the voice engine. The
events, the audio tap and the avatar's frames are all stamped with it. To map
it to your own clock, compare `t_ms` of the `hello` event (or of
`GET /api/realtime/playback`) with the time you received it.

## Event stream: `GET /api/realtime/events`

Server-sent events. Each is one `data:` line of JSON with `type`, `v` (the
contract version) and `t_ms`. The first is `hello`, with the same fields as
`/api/realtime/playback`, so a reader that joins late knows the state. A
comment line (`: keepalive`) is sent every 15 s of quiet. A reader that falls
512 events behind is disconnected and should connect again.

| `type` | Fields | Meaning |
|---|---|---|
| `turn.state` | `state` | `listening`, `user_speaking`, `thinking`, `speaking`, `interrupted`, `paused`. Sent on change only. |
| `user.speech.start` | | Voice activity began. |
| `user.speech.end` | `kept`, `silence_ms` | It ended. `kept` is false for a sound too short to be a phrase. `silence_ms` is the quiet that had already passed when the end was known: the person stopped at `t_ms - silence_ms`. |
| `user.transcript.partial` | `text` | What has been made out so far. May change. |
| `user.transcript.final` | `text` | What the agent is answering (also sent for typed text). |
| `agent.speech.start` | `utterance`, `rate` | An utterance begins. `utterance` counts up; `rate` is its sample rate. |
| `agent.speech.chunk` | `utterance`, `text`, `offset_ms`, `duration_ms`, `play_at_ms`, `marks` | A chunk was handed to the output. `text` is the sentence it belongs to. `offset_ms` is its place in the utterance's sound; `play_at_ms` is when it starts to play, on the clock. `marks` are mouth timings `[start_ms, end_ms, kind]`, in utterance time. |
| `agent.cue` | `utterance`, `kind`, `value`, `offset_ms`, `play_at_ms` | An expression cue: `kind` is `emotion`, `gesture` or `gaze`. Sent ahead, with the chunk it rides on; act on it at `play_at_ms`. |
| `agent.speech.cut` | `utterance`, `offset_ms`, `sample`, `reason`, `reaction_ms` | The voice was stopped at `offset_ms` (`sample` is the same point in samples). `reason` is `barge` or `stop`. Sent the moment it is decided, before the turn winds down. Nothing of this utterance follows. |
| `agent.speech.end` | `utterance`, `duration_ms` | The whole utterance was played. Not sent after a cut. |
| `turn.metrics` | see Metrics | One per finished turn. |
| `voice.changed` | `voice`, `ok`, `error` | A voice swap finished (see Voice providers). |

Mark kinds come from the voice. The bundled Kokoro module sends `p` (lips
closed: m, b, p), `f` (lower lip tucked: f, v) and the vowel poses `aa`, `ee`,
`ih`, `oh`, `ou`. A voice that sends none gets an empty list; follow the
sound's level instead.

### A normal turn

```
user.speech.start       {"t_ms": 20140.0}
turn.state              {"t_ms": 20140.0, "state": "user_speaking"}
user.transcript.partial {"t_ms": 21150.3, "text": "say hello"}
user.speech.end         {"t_ms": 21650.2, "kept": true, "silence_ms": 500}
turn.state              {"t_ms": 21650.4, "state": "thinking"}
user.transcript.final   {"t_ms": 21843.9, "text": "say hello"}
turn.state              {"t_ms": 22290.1, "state": "speaking"}
agent.speech.start      {"t_ms": 22471.5, "utterance": 7, "rate": 24000}
agent.speech.chunk      {"t_ms": 22471.6, "utterance": 7, "text": "Hello there my friend.",
                         "offset_ms": 0.0, "duration_ms": 1380.0, "play_at_ms": 22471.6,
                         "marks": [[412.0, 462.0, "p"], [690.0, 740.0, "f"]]}
agent.cue               {"t_ms": 22471.7, "utterance": 7, "kind": "emotion", "value": "joy",
                         "offset_ms": 0.0, "play_at_ms": 22471.6}
agent.cue               {"t_ms": 22471.7, "utterance": 7, "kind": "gesture", "value": "wave",
                         "offset_ms": 690.0, "play_at_ms": 23161.6}
agent.speech.end        {"t_ms": 23975.0, "utterance": 7, "duration_ms": 1380.0}
turn.state              {"t_ms": 23975.1, "state": "listening"}
turn.metrics            {"t_ms": 23975.2, "mode": "structured", "voice": "af_heart",
                         "first_audio_ms": 811.3, "endpoint_delay_ms": 500.0, "interrupted": false,
                         "reaction_ms": null, "cut_ms": null, "cancelled": false}
```

### A barge-in

The person starts talking 2.1 s into the answer. The mouth closes on
`agent.speech.cut`, at once: do not wait for the sound you were sent to end.

```
turn.state              {"t_ms": 40010.2, "state": "speaking"}
agent.speech.start      {"t_ms": 40180.0, "utterance": 8, "rate": 24000}
agent.speech.chunk      {"t_ms": 40180.1, "utterance": 8, "text": "Once upon a time,",
                         "offset_ms": 0.0, "duration_ms": 1250.0, "play_at_ms": 40180.1, "marks": []}
agent.speech.chunk      {"t_ms": 41430.4, "utterance": 8, "text": "there was a robot who could not stop talking.",
                         "offset_ms": 1250.0, "duration_ms": 2900.0, "play_at_ms": 41430.4, "marks": []}
user.speech.start       {"t_ms": 42010.7}
turn.state              {"t_ms": 42010.7, "state": "user_speaking"}
agent.speech.cut        {"t_ms": 42310.9, "utterance": 8, "offset_ms": 2130.5, "sample": 51132,
                         "reason": "barge", "reaction_ms": 300.2}
turn.state              {"t_ms": 42310.9, "state": "interrupted"}
turn.state              {"t_ms": 42311.3, "state": "listening"}
turn.metrics            {"t_ms": 42312.0, "mode": "quasi", "voice": "af_heart", "first_audio_ms": 790.4,
                         "endpoint_delay_ms": 500.0, "interrupted": true, "reaction_ms": 300.2,
                         "cut_ms": 2130.5, "cancelled": false}
```

Limits to know:

- In `quasi` and `full` mode the microphone belongs to the barge monitor while
  the agent speaks, so no `user.speech.start` precedes a cut; `reaction_ms` on
  the cut is the monitor's own figure (first loud frame to the stop).
- `full` mode has no endpoint: it sends partial and final transcripts but no
  `user.speech.start` or `user.speech.end`.
- A cut that arrives before any sound (while thinking) sends
  `turn.state: interrupted` and no `agent.speech.cut`; the turn's metrics say
  `cancelled`.

## Playback position: `GET /api/realtime/playback`

`{t_ms, state, speaking, utterance, position_ms, rate, latency_ms}`.
`position_ms` is how far into the utterance the speaker is now, counted from
when each chunk was handed to the output, not from what has been synthesised.
After a cut it stays at the cut point until the utterance is over; with nothing
being said it is `null`.

It does not read the sound card's own sample count. If lips lead the sound, set
`voice.output_latency_ms` to the card's delay: the position and every
`play_at_ms` move by it. A client that plays the audio itself (below) knows its
own playhead better than the server does: use the chunk offsets with that.

## Voice: marks, feeling, cues

- **Marks.** A voice's `synth()` yields mono float32 chunks. A chunk may carry
  `marks`: `[[start_s, end_s, kind], ...]` in seconds from the chunk's start.
  `jaeger_agent.core.scene.Clip` is a NumPy array that holds them
  (`clip = samples.view(Clip); clip.marks = [...]`). They reach the event
  stream, the audio outputs and the avatar unchanged.
- **Feeling.** If `synth` takes a `feeling` keyword, each line of a reply is
  given the feeling the model chose for it (`engine.feel`, or a cue below).
  A voice without the keyword is called as before.
- **Expression cues** (`voice.expression_cues`, off by default). The model is
  told it may write `<emotion:NAME>`, `<gesture:NAME>` and `<gaze:NAME>` in its
  reply. They are taken out of what is spoken and sent as `agent.cue` at their
  place in the sound; the built-in avatar acts on them through its own tool
  (`gesture` as its `action`, `gaze` as its `look`). An emotion written first
  in a sentence is that sentence's feeling for the voice. A cue's place is the
  share of the sentence's letters before it, not a word timing. A cue can only
  move the body: it cannot call a tool or change a permission. The chat text
  still shows the tags as written.

## Voice providers

`voice.voice` is `voice` or `provider:voice`. Without a provider it is the
installed module that fills the `tts` slot, as in 1.6.2. A provider is an
installed Jaeger `tts` module, by its module name, or one an app registered:

```python
from jaeger_agent.core import parts
parts.register_provider("tts", "studio", my_module)   # anything with open_voice()
```

`open_voice(*, voice, language, **more)` returns a voice with
`synth(text, *, voice=None, feeling="")` (both keywords optional),
`sample_rate`, and optionally `close()`. `GET /api/capabilities` lists the
known names in `now.voice_providers`.

- **Swap without a restart.** `POST /api/settings/patch` with only
  `{"changes": {"voice": {"voice": "studio:alice"}}}` answers
  `{"restarted": false, "voice": "switching"}`. Only the voice part is opened,
  on the thread that owns the voice, after the turn in progress. `voice.changed`
  then says how it went; when `ok` is false the old voice keeps speaking and
  the setting goes back to it. Any other voice setting still restarts the
  voice engine.
- **Sample rates.** A provider may run at any rate. The speaker is given the
  rate with the sound, the duplex device resamples to its 48 kHz, and events
  and tap frames say the rate. Nothing assumes 24000 Hz.

## Where the audio goes

`voice.output`:

| Value | The voice goes to |
|---|---|
| `device` | The sound card `voice.output_device` (default; `GET /api/device` lists them). |
| `stream` | No local sound. A client plays the audio tap. |
| `none` | Nowhere, for tests and headless runs. |

`stream` and `none` are the same silent sink: it keeps a speaker's time, so
turn taking, the avatar and the events run as they would aloud.

**Audio tap: `GET /api/realtime/audio`.** Everything the mouth says, in every
output mode. A stream of frames: a 4-byte big-endian length, that many bytes of
JSON, then `bytes` bytes of signed 16-bit little-endian mono sound.

- `{"type": "audio", "utterance", "text", "offset_ms", "duration_ms", "play_at_ms", "rate", "samples", "bytes"}`
- `{"type": "cut", "utterance", "offset_ms", "bytes": 0}`: stop playing and drop what you hold.
- `{"type": "keepalive", "bytes": 0}` every 15 s of quiet.

To record the avatar with sound, lay each frame at `play_at_ms` beside the
avatar frames' `t_ms`.

## Speak or play: `POST /api/speak`

- `{"text": "..."}` is read aloud in the agent's voice (the same as `/api/read`).
- `{"audio": "<base64 s16le mono>", "rate": 44100, "marks": [[start_s, end_s, kind]], "cues": [{"at": seconds, "call": {"emotion" | "action" | "look": name}}], "text": "caption"}`
  plays ready sound. `marks`, `cues` and `text` are optional.

Either goes through the normal path: it waits its turn, plays through the
chosen output, sends the same events, drives the avatar, and is cut by
`POST /api/stop` or a barge-in. No model runs and the conversation is not
changed. The body may be up to 16 MB. It needs the voice engine (409 without).

## Listening modes: `GET /api/audio/modes`

`{active, running, voice_enabled, status, progress, modes: [{name, active, ready, why}]}`
for `plain`, `structured`, `quasi` and `full`. `ready` is whether the mode can
run on this machine and `why` says what is missing (for example pyaec).

`POST /api/audio/modes {"mode": "quasi"}` changes it. A mode that is not ready
is refused with 409 and nothing is touched. Otherwise the voice engine starts
again (this is not a hot switch); until `status` is `ready`, `progress` is the
last thing start-up said it was doing, and a settings change that would
restart the engine again gets 409.

## Metrics: `GET /api/realtime/metrics`

`{mode, voice, turns, dropped, cancelled, interrupted}`. `turns` holds the last
200 `turn.metrics`:

| Field | Meaning |
|---|---|
| `mode`, `voice` | The listening mode and voice the turn ran with. |
| `first_audio_ms` | From the end of the person's phrase being known (or the typed text arriving) to the first sound out. |
| `endpoint_delay_ms` | The quiet waited to decide the phrase had ended. Add it for "they stopped talking" to first sound. |
| `interrupted`, `cut_ms`, `reaction_ms` | Whether the reply was cut, where, and how long after their voice began. |
| `cancelled` | Cut before any sound was made. |

`dropped` counts phrases heard and let go (noise, echo, not addressed).

## Seams for apps

| Need | Supported way |
|---|---|
| Serve your own pages | `--ui DIR` on `python -m jaeger_agent.ui` and `jaeger_agent.ui.desktop`. `DIR/index.html` is required; `DIR/identity/icons.json`, if present, supplies the icons. |
| Add routes | `--routes your.module`, or `jaeger_agent.ui.routes.register(module)`. The module has `answer(app, method, path, body) -> (status, data) | None` and may reply with `Stream`, `File` or `Bytes` (`jaeger_agent.ui.replies`). App routes are asked first, except for `/api/permissions*`, which only the agent's own routes answer. |
| Take a large upload | `LIMITS = {"/api/your/path": 4_000_000}` in the routes module. Other paths keep 256 kB; no route gets more than 64 MB. |
| Avatar picture | `GET /api/avatar/stream`: frames in the tap's layout, header `{"type": "frame", "t_ms", "width", "height", "bytes"}` then RGB24. `?format=mjpeg` gives a motion JPEG for an `<img>` when Pillow is installed. |
| Avatar size | `avatar.width`, `avatar.height` (16 to 2048), `avatar.fps`: `POST /api/avatar/settings`, applied without a restart. |
| Join a running service | A desktop started on a port where `GET /health` answers `application: "jaeger-agent"` with the same `state_dir` uses that service and starts none. A different `state_dir` or application is an error, not a second service. |

App routes and registered providers are Python in the service's process and
are trusted as such. What the contract keeps is the HTTP surface: an app route
cannot stand in for the permission routes, and neither a cue, a pack nor
`/api/speak` can reach a tool or an approval.
