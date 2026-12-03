# Jaeger Agent 1.6.2 — menu bar status, app name, closable reminders

## Menu bar

The menu bar item shows the agent's status (Ready, Working, Queued, Starting,
Offline) instead of CPU percent. Settings → Mac app → **Menu bar text** chooses
status, name and status, name only, queued count, CPU percent, or icon only.

When an approval, a scene cue or a failed start is waiting for a person, the
text turns orange and reads "Needs you", whatever text was chosen, and macOS
shows one notification per new need. **Highlight when the agent needs you** and **Notify
when the agent needs you** turn these off. The tooltip and menu use the app's own name, so
several Jaeger apps running together can be told apart.

## App name

Settings → Mac app → **App name** renames the sidebar, window title and menu
bar without a restart. Left empty, the app uses the title it was started with
(`--title`), then "Jaeger Agent". The Dock label belongs to the installed
application and does not change. App and menu bar icons are chosen in
Settings → Menu bar and Appearance as before; custom image upload is not built.

## Scheduled reminders

- A scheduled message reaches the agent and the chat as
  `[Scheduled: <name>] <prompt>`, so both know which schedule sent it.
- The newest message of each schedule carries **Done** and **Pause** in the
  chat. Done sets the schedule to `done`; it does not run again and is listed
  under Scheduled tasks → Completed & cancelled.
- The agent has a `complete_schedule(name)` tool for when the owner confirms a
  reminder in words. It needs no approval, because it only stops one schedule,
  and it refuses inside the scheduled turn itself: a reminder cannot confirm
  itself.
- `POST /api/schedules/state` accepts `done` beside active, paused, cancelled.
- A message typed while scheduled work runs is queued ahead of the next
  scheduled run, as before. The composer now says why a message cannot be sent
  when the agent is starting or stopped, instead of a silently disabled button.

Not changed: schedules still run back to back when due; an every-minute
schedule with spoken replies keeps the agent busy most of each minute until it
is paused or marked done.

## Updating

Packaged installs: Settings → Updates → Install → Restart now. Apps that pin
the Agent (Mochi, Jaeger Avatar) update their own pin.
