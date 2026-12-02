/** integrations page: owns its catalog queries and form state. */
import { useState } from 'react';
import { api } from '../api';
import type { CatalogTool, Connection } from '../types';
import { Badge, Card, Field, Toggle } from './controls';
import { useDraft, usePageControls, usePageQuery, type PageProps } from './usePageControls';
export function IntegrationsPage(props: PageProps) {
  const { settings, setSettings, act, setError } = props;
  const { saveButton } = usePageControls(props);
  const [connections, setConnections] = useState<Connection[]>([]);
  const [catalogs, setCatalogs] = useState<Record<string, CatalogTool[]>>({});
  const [connectionName, setConnectionName] = useDraft('agent-integrations-connectionName');
  const [connectionUrl, setConnectionUrl] = useDraft('agent-integrations-connectionUrl');
  usePageQuery('/api/integrations', setConnections, setError, 30000);
  return (
    <>
      <div className="page-actions">{saveButton}</div>
      <Card title="Add MCP service">
        <div className="form-grid">
          <Field label="Connection name">
            <input
              value={connectionName}
              onChange={(e) => setConnectionName(e.target.value)}
            />
          </Field>
          <Field label="Streamable HTTP endpoint">
            <input
              placeholder="http://127.0.0.1:8780/mcp"
              value={connectionUrl}
              onChange={(e) => setConnectionUrl(e.target.value)}
            />
          </Field>
        </div>
        <button
          disabled={!connectionName || !connectionUrl}
          onClick={() => {
            setSettings({
              ...settings,
              integrations: [
                ...settings.integrations,
                {
                  name: connectionName,
                  url: connectionUrl,
                  token_env: "",
                  enabled: false,
                  allowed_tools: [],
                  timeout_s: 20,
                },
              ],
            });
            setConnectionName("");
            setConnectionUrl("");
          }}
        >
          Add connection
        </button>
      </Card>
      {settings.integrations.map((c, index) => {
        const change = (patch: Partial<Connection>) =>
          setSettings({
            ...settings,
            integrations: settings.integrations.map((s, i) =>
              i === index ? { ...s, ...patch } : s,
            ),
          });
        const health = connections.find((s) => s.name === c.name);
        return (
          <Card key={c.name + index} title={c.name}>
            <div className="list-row">
              <span>{c.url}</span>
              <Badge tone={health?.connected ? "ok" : ""}>
                {health?.connected ? "Connection tested" : "Not connected"}
              </Badge>
              <button
                onClick={() =>
                  act(async () => {
                    const r = await api<{
                      ok: boolean;
                      tools: CatalogTool[];
                      error?: string;
                    }>("/api/integrations/test", { name: c.name });
                    if (!r.ok) throw new Error(r.error);
                    setCatalogs((v) => ({ ...v, [c.name]: r.tools }));
                    setConnections(await api("/api/integrations"));
                  }, "Connection tested. Select permitted tools, then save.")
                }
              >
                Test & discover
              </button>
              <button
                onClick={() =>
                  setSettings({
                    ...settings,
                    integrations: settings.integrations.filter(
                      (_, i) => i !== index,
                    ),
                  })
                }
              >
                Remove
              </button>
            </div>
            <Field label="Token environment variable">
              <input
                value={c.token_env}
                onChange={(e) => change({ token_env: e.target.value })}
              />
            </Field>
            <Toggle
              label="Enable this connection"
              checked={c.enabled}
              onChange={(b) => change({ enabled: b })}
            />
            <Field label="Granted tool names (comma-separated)">
              <input
                value={c.allowed_tools.join(", ")}
                onChange={(e) =>
                  change({
                    allowed_tools: e.target.value
                      .split(",")
                      .map((t) => t.trim())
                      .filter(Boolean),
                  })
                }
              />
            </Field>
            {catalogs[c.name]?.map((t) => (
              <div className="list-row" key={t.name}>
                <div>
                  <strong>{t.name}</strong>
                  <span>{t.description}</span>
                </div>
                <Toggle
                  label={`Grant ${t.name}`}
                  checked={c.allowed_tools.includes(t.name)}
                  onChange={(b) =>
                    change({
                      allowed_tools: b
                        ? [...c.allowed_tools, t.name]
                        : c.allowed_tools.filter((n) => n !== t.name),
                    })
                  }
                />
              </div>
            ))}
            {health?.error && <p className="error">{health.error}</p>}
          </Card>
        );
      })}
    </>
  );
}
