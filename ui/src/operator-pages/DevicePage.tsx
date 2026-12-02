/** device page: owns its catalog queries and form state. */
import { useState } from 'react';
import { api } from '../api';
import type { Device } from '../types';
import { Badge, Card } from './controls';
import { usePageQuery, type PageProps } from './usePageControls';
export function DevicePage(props: PageProps) {
  const { state, act, setError } = props;
  const [device, setDevice] = useState<Device | null>(null);
  usePageQuery('/api/device', setDevice, setError, 3000);
  return device ? (
    <>
      <div className="stats">
        <Card title="Processor">
          <strong className="metric">
            {device.cpu_percent === undefined
              ? "Unavailable"
              : `${device.cpu_percent}%`}
          </strong>
          <small>{device.machine}</small>
        </Card>
        <Card title="Memory">
          <strong className="metric">
            {device.ram_percent === undefined
              ? "Unavailable"
              : `${device.ram_percent}%`}
          </strong>
          <small>
            {device.ram_total_gb ? `${device.ram_total_gb} GB total` : ""}
          </small>
        </Card>
        <Card title="Storage">
          <strong className="metric">{device.disk_free_gb} GB</strong>
          <small>Free on the state volume</small>
        </Card>
      </div>
      <div className="cards-grid">
        <Card title="Robot connection">
          <h3>{state.robot_name}</h3>
          <p>{device.hostname}</p>
          <p className="dim">{device.platform}</p>
          <div className="page-actions">
            <button onClick={() => act(() => api("/api/start", {}))}>
              Start / restart agent
            </button>
            <button
              className="danger"
              onClick={() => act(() => api("/api/stop", {}))}
            >
              Stop agent work
            </button>
          </div>
          <p className="dim">
            Agent Stop cancels software work. Physical emergency stops remain
            on the robot.
          </p>
          {device.capabilities.length ? (
            device.capabilities.map((c) => (
              <div className="list-row" key={c.name}>
                {c.name}
                <Badge>{c.status}</Badge>
              </div>
            ))
          ) : (
            <p className="dim">
              No hardware capabilities reported by a connected robot.
            </p>
          )}
        </Card>
        <Card title="Installed modules">
          {device.modules.map((m) => (
            <div className="list-row" key={m.name}>
              <strong>{m.name}</strong>
              <Badge tone={m.installed ? "ok" : ""}>
                {m.version || "Not installed"}
              </Badge>
            </div>
          ))}
          <p className="dim">
            Installed modules are listed separately from connected hardware.
          </p>
        </Card>
      </div>
    </>
  ) : (
    <p className="dim">Reading device health…</p>
  );
}
