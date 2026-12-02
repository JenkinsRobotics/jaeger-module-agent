/** tools page: owns its catalog queries and form state. */
import { useState } from 'react';
import type { Tool } from '../types';
import { Badge, Card, Toggle } from './controls';
import { usePageControls, usePageQuery, type PageProps } from './usePageControls';
export function ToolsPage(props: PageProps) {
  const { settings, setError } = props;
  const { agent, saveButton, search, matches } = usePageControls(props);
  const [tools, setTools] = useState<Tool[]>([]);
  usePageQuery('/api/tools', setTools, setError, 30000);
  return (
    <>
      <div className="page-actions">
        {search}
        {saveButton}
        <Toggle
          label="Agentic tools enabled"
          checked={settings.agent.tools_enabled}
          onChange={(b) => agent({ tools_enabled: b })}
        />
        <Toggle label="Read-only tool admission" checked={Boolean(settings.agent.read_only_tools)}
          onChange={(read_only_tools) => agent({ read_only_tools })} />
      </div>
      <Card title="Tool registry">
        {tools
          .filter((t) => matches(t.name + " " + t.description))
          .map((t) => (
            <div className="list-row" key={t.name}>
              <div>
                <strong>{t.name}</strong>
                <span>{t.description}</span>
                <small>
                  {t.category} · {t.side_effect}
                  {t.permission ? ` · ${t.permission}` : ""}
                </small>
              </div>
              <Badge tone={t.available ? "ok" : ""}>
                {t.available ? "Available" : "Unavailable"}
              </Badge>
              <Toggle
                label={`Enable ${t.name}`}
                disabled={Boolean(settings.agent.read_only_tools) && t.side_effect !== "read"}
                checked={!settings.agent.disabled_tools.includes(t.name) && (!settings.agent.read_only_tools || t.side_effect === "read")}
                onChange={(b) =>
                  agent({
                    disabled_tools: b
                      ? settings.agent.disabled_tools.filter(
                        (n) => n !== t.name,
                      )
                      : [...settings.agent.disabled_tools, t.name],
                  })
                }
              />
            </div>
          ))}
      </Card>
    </>
  );
}
