# Desktop review — December 1, 2026

Reviewed `4abeeb0..0e4d505` on `dev`. The subsequent user clarification also
approved completing Agent space. JaegerAI and JaegerAvatar were reference
repositories; their sources were not changed by this review.

## Fixed

- Active-tab closing waited for no switch and immediately re-added the tab.
  It now waits for the selected conversation to change. Tabs support arrow,
  Home and End navigation, and tolerate invalid saved tab preferences.
- Deleting an active voice conversation erased it before the asynchronous
  switch succeeded. Switching and deletion now run together on the existing
  engine's worker; a failed switch preserves the original history. Deleted
  initial chats no longer reappear at startup. Cached context/activity is
  cleared, while task receipts and workspace files are explicitly retained.
- The composer called any configuration with 20 disabled tools “Read only.”
  Composer and menu now compare the same actual tool catalog. Unclassified
  tools count as non-read tools; unknown configurations display Custom access.
- Empty Pinned/Recent drop targets disappeared, and folders with those names
  collided with built-in groups. Targets now remain available and have separate
  identities. Wide rail labels no longer have duplicate tooltips.
- Chat menus could overflow short windows. Their position uses their measured
  height, they scroll, and Escape restores focus. Avatar menus close on Escape.
  Pane dividers support keyboard resizing, visible focus and pointer cancellation.
- Dictation passed the raw Whisper model instead of its text-returning node.
  It now borrows the node, releases failed/abandoned recordings, and prevents
  conflicting runtime changes while recording/transcribing. Voice mode is
  disabled during dictation. Native downloads and missing desktop route names
  are enabled for the existing workspace/navigation controls.
- The avatar reload failure was reproduced as **“Failed to fetch dynamically
  imported module: http://127.0.0.1:<retired-port>/stage/tools.js.”** The old
  iframe could still import modules after its renderer server was replaced.
  Apply now detaches it before replacing the renderer; avatar form edits stay
  local until Apply. A 16-switch stress check passes without page errors.
- Imported page navigation now updates the URL and maps the old `home` target
  to Conversation, preventing a blank page after playing a scene.
- Every action button sent `action`, but the supported renderer command is
  `act`. The HTTP adapter now translates this; offered actions are acknowledged.
- Text attachments could exceed the server's 16,000-character message limit.
  Reads and combined attachment sizes now respect the remaining message budget.

## Agent space

Agent → Workspace shows actual files under the existing instance workspace,
recent primary/helper task receipts, and persistent goals. Tasks & helpers opens
that same component's Tasks view. Files can be created, previewed, edited with
revision conflict checks, downloaded, or included in an agent work request.
Unsaved file edits survive section changes and reloads within the same window.

Goal steps use the existing primary queue and model. Helper receipts retain their
parent task/goal where that context is available. Pausing a goal requests task
cancellation; completion is explicit, and active work blocks completion even
when it falls outside the most recent 100 task receipts. Goals do not introduce
an independent agent loop or an automatic background scheduler.

Workspace paths reject traversal, absolute paths and file/directory symlinks.
Text previews are bounded and handle UTF-8 truncation. Existing files require
an unchanged revision before saving. New mutation endpoints use the same
loopback/origin/JSON-request guard as existing routes.

## Verification and limits

- TypeScript type check, production build and 24 UI unit tests.
- Real-server browser coverage: 20 tests, including avatar reload stress,
  all 22 pages at 1440/1100/700px, compact chat with inset header, drag/drop,
  active/deleted tabs, saved bottom tray state, file edits/downloads/draft
  restoration, goals, inline access settings and the existing imported pages.
- Full Python suite: **831 passed** (the known pywhispercpp shutdown warning remains).
  Regression coverage includes successful/failed voice-session deletion,
  persistence, goal execution through the primary runtime, helper ownership,
  cancellation, stale file revisions and hostile-origin requests.
- Real data on port 8791 was not used for setting/chat mutations. Browser tests
  use temporary state on port 8793; model/runtime tests use isolated fixtures.
- The Mochi venv failure is an incomplete/missing MCP SDK: `mcp` imports, but
  `mcp.server.fastmcp` does not. The same integration test passes in Avatar's
  complete agent venv. No change to Mochi's environment was made.

These still need manual verification:

| Check | Limit |
| --- | --- |
| Native header drag, double-click and full-screen | Headless Chromium does not exercise Cocoa window chrome. |
| Native Quick Ask/menu-bar launch and save dialog | Web layout/download tested; native interactions not exercised in this pass. |
| Voice mode, microphone switch and dictation with human speech | Lifecycle, setting guards and adapter selection tested; no live microphone speech session performed. |
| Whole-body/turn on a rigged 3D look | Bundled mascot offers zoom, not these capabilities. |
| Each offered gesture's visual quality | Command acknowledgement tested; not an artistic review of every animation. |

The bottom tray remains a saved, working toggle displaying a placeholder;
choosing its contents remains a product decision. Rapid avatar navigation can
still log benign BrokenPipe/ConnectionReset messages in the separate animation
server. The existing pywhispercpp destructor warning appears at Python test
shutdown. Neither is silently classified as a verified native/voice fix.

## Removed and retained layout code

Removed unused HINTS entries, the superseded Tasks rendering/fetching code,
old page-heading CSS and the removed avatar-header CSS. App.tsx became smaller.
Shared AppShell status-bar support, card styles and Rich TUI rules remain because
they still have supported consumers or reusable component contracts.
