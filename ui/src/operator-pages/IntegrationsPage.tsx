/** Editable connections, using the same primary runtime and tool grants. */
import { useEffect, useState } from "react";
import { api } from "../api";
import { SettingsPage } from "../SettingsPage";
import type { CatalogTool, Connection, Settings } from "../types";
import { ConnectionCard } from "../integrations/ConnectionCard";
import { usePageQuery, type PageProps } from "./usePageControls";
import "../integrations/connections.css";
type Preset = {
  id: string;
  title: string;
  description: string;
  transport: Connection["transport"];
  url?: string;
  command?: string;
  args?: string[];
  token_env?: string;
};
export function IntegrationsPage({
  settings,
  setSettings,
  act,
  setError,
}: PageProps) {
  const [presets, setPresets] = useState<Preset[]>([]),
    [health, setHealth] = useState<Connection[]>([]),
    [original, setOriginal] = useState(settings.integrations),
    [draft, setDraft] = useState(settings.integrations),
    [catalogs, setCatalogs] = useState<Record<string, CatalogTool[]>>({}),
    [busy, setBusy] = useState(false),
    [query, setQuery] = useState("");
  usePageQuery("/api/integrations/presets", setPresets, setError);
  usePageQuery("/api/integrations", setHealth, setError);
  useEffect(() => {
    if (JSON.stringify(draft) === JSON.stringify(original)) {
      setDraft(settings.integrations);
      setOriginal(settings.integrations);
    }
  }, [settings.integrations]); // preserve an unsaved edit across polling
  const dirty = JSON.stringify(draft) !== JSON.stringify(original);
  const run = (fn: () => Promise<void>, message: string) =>
    act(async () => {
      setBusy(true);
      try {
        await fn();
      } finally {
        setBusy(false);
      }
    }, message);
  const save = () =>
    run(async () => {
      const r = await api<{ settings: Settings }>("/api/integrations/save", {
        connections: draft,
        expected: original,
      });
      setSettings(r.settings);
      setDraft(r.settings.integrations);
      setOriginal(r.settings.integrations);
      setHealth(await api("/api/integrations"));
    }, "Connections saved. The current model and conversation are unchanged.");
  const add = (p: Preset) => {
    let name = p.id,
      n = 2;
    while (draft.some((c) => c.name === name)) name = p.id + "_" + n++;
    setDraft([
      ...draft,
      {
        name,
        preset: p.id,
        transport: p.transport,
        url: p.url || "",
        command: p.command || "",
        args: p.args || [],
        token_env: p.token_env || "",
        enabled: false,
        allowed_tools: [],
        allowed_channels: [],
        timeout_s: 20,
      },
    ]);
  };
  return (
    <SettingsPage
      title="Integrations & MCP"
      hint="Connect the agent to your tools, channels and creative workspace."
    >
      <div className="connections-page">
        <div className="page-actions">
          <input
            type="search"
            aria-label="Search integrations"
            placeholder="Search integrations"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button disabled={!dirty || busy} onClick={() => void save()}>
            Save connections
          </button>
          {dirty && (
            <button
              disabled={busy}
              onClick={() =>
                void run(async () => {
                  const s = await api<Settings>("/api/settings");
                  setSettings(s);
                  setOriginal(s.integrations);
                  setDraft(s.integrations);
                }, "Connections reloaded.")
              }
            >
              Discard & reload
            </button>
          )}
        </div>
        <p className="muted">
          {draft.length} configured · {health.filter((c) => c.connected).length}{" "}
          tested successfully. Save edits before testing. Discovery does not
          grant tools; enabled connections still follow agent permissions.
        </p>
        <div
          className="integration-presets"
          aria-label="Available integrations"
        >
          {presets
            .filter((p) =>
              (p.title + " " + p.description)
                .toLowerCase()
                .includes(query.toLowerCase()),
            )
            .map((p) => (
              <article key={p.id} className="integration-preset">
                <h3>{p.title}</h3>
                <p>{p.description}</p>
                <button
                  disabled={busy || draft.length >= 32}
                  aria-label={`Add ${p.title}`}
                  onClick={() => add(p)}
                >
                  Add connection
                </button>
              </article>
            ))}
        </div>
        <h2>Configured connections</h2>
        {!draft.length && (
          <p>No connections configured. Add a service above to get started.</p>
        )}
        {draft.map((c, i) => (
          <ConnectionCard
            key={(c.preset || "custom") + i}
            connection={c}
            health={health.find((h) => h.name === c.name)}
            tools={catalogs[c.name] || []}
            dirty={
              JSON.stringify(c) !==
              JSON.stringify(original.find((o) => o.name === c.name))
            }
            busy={busy}
            error={setError}
            change={(patch) =>
              setDraft((ds) =>
                ds.map((v, j) => (j === i ? { ...v, ...patch } : v)),
              )
            }
            remove={() => setDraft((ds) => ds.filter((_, j) => j !== i))}
            test={() =>
              void run(async () => {
                const result = await api<{
                  ok: boolean;
                  tools: CatalogTool[];
                  error?: string;
                }>("/api/integrations/test", { name: c.name });
                setHealth(await api("/api/integrations"));
                if (!result.ok)
                  throw new Error(result.error || "Connection failed");
                setCatalogs((cs) => ({ ...cs, [c.name]: result.tools }));
              }, "Connection tested. Select tool grants and save to enable them.")
            }
          />
        ))}
      </div>
    </SettingsPage>
  );
}
