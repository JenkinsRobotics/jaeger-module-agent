# Settings and integrations review — December 1, 2026

Implementation target: **Jaeger Agent, dev**. JaegerAI v1.0.5 is a reference
only. This work retains the current macOS interface, local Gemma default,
primary agent loop, avatar packs, workspace, scripted scenes and robot controls.
The avatar gallery/list and About changes in `803f16f` are included in the review.

## Reference coverage

Reviewed JaegerAI's `SettingsWorkspace`, `PersonalSettings`,
`GatewaySettingsPages`, `PreferencePages`, `IntegrationsPage` and `ModelsPage`
in the v1.0.5 checkout. A surface can share a design without requiring Agent to
run a second JaegerAI gateway or advertise services that are not installed.

| JaegerAI area | Jaeger Agent control and status |
| --- | --- |
| General/composer | General: theme, text size, reduced motion, sending shortcut and background completion notifications. Context usage remains in the existing rail menu. |
| Mac app/identity | Identity, App icon, Menu bar, Mac app and Keyboard & windows; existing native launch-at-login, Dock, window pinning and Quick Ask controls retained. |
| Models/JEV | Models discovers local files and OpenAI-compatible provider catalogs. Agent runtime exposes sampling, GPU/context and turn limits. Models & embodiment links models, voice, perception, avatar and robot capabilities. The default remains local Gemma. |
| Permissions & safety | Dedicated policy page plus existing individual tool/read-only controls. External integration calls now consult the host policy and can request one-action approval in the desktop. No desktop approval bypasses a paused/read-only host, helper restrictions or hardware grants. |
| Autonomy/governor | Autonomy & limits exposes bounded idle goal cadence; Scheduled work retains its independent enablement. Resource controls remain explicit model/runtime settings. No automatic high-load governor or full deep-sleep lifecycle is claimed. |
| Voice/avatar/embodiment | Existing Voice, Audio & perception, Avatar runtime, library, output and display pages retained; the new embodiment index organizes their access. |
| Connections/MCP | Editable service cards, HTTP and stdio MCP, stored credential references, connection tests, explicit tool grants and hot reload without model restart. |
| Memory | Existing fact inspection/edit/save/forget, retrieval tools, conversation history and data export remain available. No invented memory database or separate agent is introduced. |
| Tools/skills | Existing registry availability, permission tiers, individual toggles, installed-skill search and personal skill authoring retained. Capability map identifies advanced skill tools and unfinished automatic training/promotion. |
| System/import/update | Existing diagnostics, telemetry, storage, credentials, settings/history export and configuration import retained. Updates checks upstream development state; it does not silently deploy a release. |
| Browser/vault/remote devices | No equivalent native browser vault, remote-device enrollment or inbound channel hub exists in this standalone runtime. These are not represented by nonfunctional toggles. External tools can connect through MCP; credentials use Agent's existing private store. |
| JaegerAI-specific preferences | Follow-up prediction generation, notification sounds, screen wake-lock, life-needs pyramid and virtual-office automation were not copied without their owning runtime. Existing capabilities are preserved; this review is not a claim of full JaegerAI feature parity. |

## Integration cards

- **Aether Studio & Aether-CAD:** Streamable HTTP MCP preset, initially
  `http://127.0.0.1:8780/mcp`. Endpoint and token reference are editable.
- **Discord and Slack:** actual outbound bot adapters, credential storage,
  identity checks, allowed channel IDs and the `send_message` grant. Connection
  tests do not send messages. Incoming messages/listeners are not connected.
- **REA:** editable stdio preset `npx -y rea-agents mcp`. Testing explicitly
  launches that command; npx can fetch the package. Saving does not launch it.
- **Minecraft / Mindcraft, Blender and DaVinci Resolve:** editable MCP bridge
  presets. These require a separately installed server and its real endpoint or
  command. Agent does not pretend the JaegerAI Mineflayer host is bundled.
- **Custom MCP:** HTTP endpoint or executable plus argument list; no shell
  interpretation. The local MCP subprocess inherits a small environment and
  only the explicitly selected credential, not the full application's keys.

Every new card starts disabled with no tool grants. Discovery never grants
execution. Slack/Discord use fixed API hosts and reject redirects; outbound
messages require an allowed channel. Discord disables automatic mentions and
Slack disables link/media unfurling. Authentication failures do not show as
successful connections. Connection status is a test result, not a claim of a
persistent socket. Native services are verified through mocked API contracts;
no Slack or Discord message was sent during this review.

Agent tools can list configured integration names and discover granted schemas.
They do not receive stored credential values. Revoking the final connection
refreshes existing sessions' dispatch maps so an old tool cannot remain cached.

## Permissions and configuration integrity

Connection saves are scoped to connections and validate an expected prior
revision. Concurrent edits reject rather than overwrite. Saving while the agent
or helpers are active is refused. It does not reload the local model or replace
unrelated avatar, voice, agent or app preferences.

The prior integration tool wrapper checked named tool grants but did not call
the host permission policy. It now explicitly checks external-effect permission
before transport. The desktop's default host confirmation provider can ask for
one-action approval; an explicitly supplied host policy still governs. Local
writes retain the existing configured policy. Hardware and privileged tiers
retain their host confirmation and capability gates.

Approval receipts show the connection, tool and proposed arguments. They are
single-use, expire, and fail closed on cancellation/shutdown. No standing grant
or automatic approval is added. Requests and API credentials are not persisted
in the approval queue. All mutation routes retain the existing same-origin gate.

## Code organization

- `core/connection_config.py`: portable validated connection schema.
- `core/mcp_transport.py`: MCP SDK lifecycle and subprocess/HTTP transport.
- `core/messaging_transport.py`: native outbound channel API contracts.
- `core/integrations.py`: grants, health/redaction and agent tool adapters.
- `ui/integration_settings.py`: preset catalog and scoped hot configuration.
- `ui/approvals.py`: cancellation-aware one-action approval queue.
- `ui/routes/connections.py` and `permissions.py`: narrow HTTP adapters.
- `ui/src/integrations/`: card editor and shared-theme layout.
- Settings pages and approval presentation are separate components.

## Evidence

- Full Python regression: **920 passed**. Subsequent targeted regression after
  integration discovery/revocation changes: **87 passed**, including the new
  cases and added cross-origin checks.
- UI unit tests: **26 passed**; production TypeScript/Vite build passed.
- Real HTTP MCP reconnect/grant tests and a real local stdio MCP subprocess
  exercised session creation, discovery, invocation and cleanup.
- Browser checks cover editing/persistence, conflict rejection, approval UI,
  settings navigation and layouts at 1440, 880 and 390 pixels. Full browser suite: **39 passed**.
- Fresh local Gemma acceptance: **8/8 passed** (research/write/readback,
  helper creation, schedule creation/dispatch, board deliverable, bounded idle
  cadence, startup and public source retrieval), in temporary state without
  physical hardware. Evidence: `/tmp/jaeger-final-live-capabilities.json`.

MCP SDK deprecation warnings, a pywhispercpp destructor warning after the test
process finished, and renderer BrokenPipe logs on browser navigation were
observed. They did not fail checks; the renderer warning originates in the
separate animation package. Physical hardware and live channel credentials are
not qualified by these tests.

Native messaging contracts were checked against the official
[Slack authentication](https://docs.slack.dev/reference/methods/auth.test/),
[Slack message](https://docs.slack.dev/reference/methods/chat.postMessage/),
[Discord user](https://docs.discord.com/developers/resources/user#get-current-user)
and [Discord message](https://docs.discord.com/developers/resources/message#create-message)
documentation. No external application was silently enabled or installed.


## Settings navigation correction

Settings entry IDs are distinct from their shared operational views. The
Settings rail remains selected for autonomy, schedules, integration/tool/skill
controls, avatar packs, device/output controls and capability-map links. The
same components and backend state are reused, without introducing a second UI.
Nested avatar preview navigation stays in Settings; explicit rail selection
still opens the requested main section.

The combined avatar-demo/navigation review passed 42 full browser checks,
28 UI unit tests and 49 targeted backend/packaging/desktop tests. A final
focused pass verifies all Settings sidebar entries, nested links and avatar
preview cleanup after preserving the original layout. The app relaunch before
this correction preserved settings, current conversation, history and all saved
conversation IDs.
