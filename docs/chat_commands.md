# Chat commands

Main chat, Quick Ask and windowed Rich TUI use one command catalogue and executor
in `ui/src/commands/`. They control the same primary runtime and selected
conversation. No terminal subprocess or second agent is started.

Type `/` to browse commands. Up/Down selects a suggestion; Tab completes it;
Enter runs a complete command using the configured send shortcut. Escape closes
suggestions. `//help` sends the literal text `/help` to the model. Unknown commands
are reported locally and never silently forwarded as prompts.

| Area | Commands |
| --- | --- |
| Conversation | `/help`, `/new`, `/clear`, `/history`, `/sessions`, `/copy`, `/save` |
| Current work | `/stop`, `/queue [message]`, `/steer <message>`, `/busy [queue\|steer]` |
| Inspection | `/status`, `/usage`, `/peek` |
| Inline controls | `/model`, `/models`, `/voice [on\|off]`, `/tools`, `/permissions` |
| Workspace shortcuts | `/skills`, `/facts`, `/plugins`, `/goal`, `/board`, `/deepthink`, `/settings` |

`/new` creates a saved conversation with empty context, retaining the old chat.
`/sessions` offers actual saved conversations for selection. Both use the existing
idle checks. All windows share the selected conversation; these are not separate
agent instances. `/clear` only hides existing saved messages in the current
window. `/history` restores them. Neither modifies stored history or model context.

`/copy` copies the last completed reply. `/save` exports the selected conversation
as Markdown, including saved outcome/error information and rows hidden by `/clear`.
A streaming reply is not included until saved. Exports use the browser download
flow (the desktop shell already enables native downloads).

`/queue message` submits to the primary queue. `/queue` lists pending messages.
`/steer message` uses the existing acknowledged steering path, with queue fallback
if the active turn ends. `/busy steer` makes ordinary Send steer while working;
`/busy queue` restores the default. This preference persists per browser profile
and synchronizes open windows sharing that profile. Stop remains an explicit
action; `/stop` cancels pending work and pauses idle goal cadence.

`/model`, `/voice`, `/tools` and `/permissions` open the existing controls inside
chat. `/voice on|off` changes spoken replies, preserving microphone preferences.
`/models` reads the Operator's discovered-model catalogue without invoking the
legacy `list_models` tool. Workspace commands offer a labeled navigation button;
Quick Ask and Rich TUI open that destination in the main window. They do not claim
to perform training, research or autonomous work just by opening a page.

`/usage` reports only available runtime token counts, model rounds and configured
context size. It is not a lifetime usage or billing total. `/peek` summarizes
observed current-turn tools; it cannot determine whether a task is healthy.
Alt+Up/Down recalls the last 50 submitted inputs and restores an unsent draft.
Recall is memory-only and is discarded when this window reloads.

Aliases: `/reset` → `/new`, `/memory` → `/facts`, `/integrations` → `/plugins`.
Settings → Keyboard & windows and `/help` render the shared catalogue.

## Remaining terminal differences

This is not complete parity with the older Mochi terminal runtime. Undo/retry with
context rewind, model downloads, live instance switching and terminal-specific
runtime/factory-reset/quit actions are not implemented as chat commands. Known
unsupported commands explain the limit or the existing UI destination. Editing
and resending still creates a new turn; it cannot reverse a tool's effects.

The existing JaegerAI parity audit remains applicable. Adding command access to
current APIs does not resolve the separate model/resource/channel/research gaps.
