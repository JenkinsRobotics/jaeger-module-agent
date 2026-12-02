# Messaging and personal installations — dev 1.6

## Setup in the app

Open **Customize → Plugins & integrations** or **Settings → Plugins & integrations**.
Both use the same connection browser, list/card views and detail editor.
Telegram, Discord and Home Assistant have setup instructions, private credential
replacement, connection testing, explicit grants and enable/disable controls.
Stored credential values are never returned to the browser. Settings → Credentials
also supports removal. Saving connection settings does not reload the model.

| Connection | Supported behavior | Required setup |
| --- | --- | --- |
| Telegram | Outbound notifications and incoming text/replies | Bot token, allowed numeric chat IDs and user IDs; `send_message` grant |
| Discord | Channel notifications, user DMs, incoming DMs and bot mentions | Bot token, allowed user IDs, allowed channel IDs for guilds, Message Content intent and `send_message` grant |
| Home Assistant | Entity-state reads and service calls | Server URL, long-lived token, explicit entity/service and tool grants |

For messaging, notifications use `send_message(connection_name, recipient_id,
text)` or the scoped `integration_call` tool. Scheduled prompts can use these
same tools. There is no automatic broadcast of every agent event. An enabled
connection and recipient grant do not bypass normal external-action permission
checks. Testing checks identity/access; it does not send a message or operate a
Home Assistant device.

Turn on **Receive messages and reply**, then save and enable the connection for
incoming chat. This also grants the reply tool. Conversation-only mode exposes no
tools to the incoming turn. **Allow agent tools after desktop approval** instead
asks for approval of each incoming task, showing its sender, destination and text;
normal runtime/tool permissions still apply afterwards. Remote messages cannot
certify an owner. Legacy remote slash/admin commands and approval buttons inside
Telegram/Discord are not implemented by this adapter.

The app must be running. Its existing primary worker processes incoming text,
with separate persistent histories per connection, chat, sender and topic.
Incoming work appears as Messaging in the shared board, Activity and OEE. It uses
the fair idle queue alongside schedules, goals, Deep Think and ready cards; it
waits for local work, microphone use and active helpers. The connection detail
shows Listening/Off/error state, waiting/replied counts, last delivery outcome
and why pending work is waiting. Stop pauses admission and interrupts the active
session; start the agent or save connections to resume.

Telegram uses long polling with a persisted cursor. Stop the old Lilith listener
before enabling the same bot here; a competing poller/webhook is reported.
Messages sent before a listener activation are ignored. Already accepted pending
messages survive restart; interrupted executions and uncertain outbound sends
are not retried automatically. Discord uses the official gateway via
`discord.py`, included in desktop/operator extras and available separately as
`jaeger-agent[messaging]`. Missing dependencies show Setup required. Unsupported
attachments and bot-authored messages are ignored. A full inbox is reported;
Discord messages rejected by a full inbox must be resent.

Wire references: [Telegram Bot API](https://core.telegram.org/bots/api),
[Discord intents](https://discordpy.readthedocs.io/en/stable/intents.html),
[Discord messages](https://docs.discord.com/developers/resources/message#create-message).

## Updating a personal Lilith installation

Lilith's older updater targets the old JROS distribution. It cannot install the
new Agent app by changing a repository URL. **Settings → Updates** now checks
published stable Agent tags independently of the current development branch.
Installation remains manual; checking does not pull, reset or overwrite code.

The **Upgrade a personal installation** panel accepts an old install folder or
its `.jaeger_os/instances/<name>` folder. Review the preview, choose a new empty
destination and optionally copy saved credentials. Preparation:

1. Copies private instance data using validated archives and SQLite snapshots.
2. Maps supported identity, voice, model and display settings into `operator.json`.
3. Resolves the selected avatar against the current avatar library, where available.
4. Imports old `sessions.db` text conversations into the current history format.
5. Retains legacy files, native memory, personal skills and workspace files.
6. Creates disabled connection presets for recognized stored tokens, without
   importing implicit owner privileges. Microphone, automation and listeners stay off.
7. Writes an upgrade report and shows a command to launch this Agent build against
   the new folder on port 8796. It does not launch or switch the running instance.

Model weights and external avatar libraries remain references. Missing model paths
are reported for reselection. Legacy executables/custom plugins are not imported
into the runtime; review their compatibility and permissions separately. The
preview does not promise complete legacy configuration parity. Corrupt history,
newer memory schemas, changed source settings and existing destinations are
rejected before publishing the new instance. The source is never overwritten.
Normal backup restore also disables incoming listeners to prevent duplicate bots.

## Verification and boundaries

Automated checks cover transport requests, recipient scopes, credential redaction,
bot/mention filtering, durable deduplication, one-worker execution, isolated
history, remote approvals, cancellation, delivery failure, connection UI, responsive
layouts, archive restore, release lookup and migration. External delivery uses
mock services; no real Telegram/Discord message or Home Assistant action was sent.

A temporary copy of the local Lilith installation loaded in the new Operator with
three imported conversations and its HAL 9000 selection. Original settings were
unchanged. The saved local model path was unavailable and flagged; no model or
listener was started. The personal installation and installed desktop were not
replaced, and this development work is not a release.

Network adapters, durable inbox, primary-worker integration, settings mapping,
migration and UI editors live in separate modules. No second agent engine or
dependency on JaegerAI/Lilith executable code was introduced.


## 1.6 release candidate follow-up

The candidate now supports scoped remote status/cancel/approval commands,
optional progress notifications and durable reply delivery. Desktop approvals
remain available; remote approval is a separate opt-in in the connection editor.
See [1.6 behavior, setup and qualification limits](release_1_6.md).
