import { useEffect, useState } from "react";
import { api } from "./App";
export type AvatarSettings = {
  enabled: boolean;
  library_dir: string;
  pack: string;
  representation: string;
  accent: string;
  width: number;
  height: number;
};
type Snapshot = {
  url: string;
  renderer_url?: string;
  stream_url?: string;
  error: string;
  status: string;
  catalog: {
    id: string;
    name: string;
    representations: string[];
    labels?: Record<string, string>;
    default_representation: string;
  }[];
};
export function Avatar({
  settings,
  onSettings,
  status,
}: {
  settings: AvatarSettings;
  onSettings: (s: AvatarSettings) => void;
  status: string;
}) {
  const [view, setView] = useState<Snapshot>({
    url: "",
    error: "",
    status: "",
    catalog: [],
  });
  const [setup, setSetup] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Snapshot>("/api/avatar")
      .then(setView)
      .catch((e) => setError(String(e)));
  }, [
    settings.pack,
    settings.representation,
    settings.library_dir,
    settings.enabled,
    settings.accent,
    settings.width,
    settings.height,
  ]);
  async function save(next: AvatarSettings) {
    try {
      setError("");
      const result = await api<Snapshot>("/api/avatar/settings", next);
      onSettings(next);
      setView(result);
      setSetup(false);
    } catch (e) {
      setError(String(e));
    }
  }
  return (
    <section className="avatar-panel" aria-label="Avatar view">
      <header>
        <select
          aria-label="Avatar"
          value={settings.pack}
          onChange={(e) => {
            const pack = view.catalog.find((p) => p.id === e.target.value);
            void save({
              ...settings,
              pack: e.target.value,
              representation: pack?.default_representation || "",
            });
          }}
        >
          {!view.catalog.length && (
            <option value={settings.pack}>Jaeger</option>
          )}
          {view.catalog.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        <button onClick={() => setSetup(!setup)} aria-label="Configure avatar">
          ⚙
        </button>
      </header>
      {setup && (
        <div className="avatar-setup">
          <label>
            Avatar library folder
            <input
              aria-label="Avatar library folder"
              value={settings.library_dir}
              onChange={(e) =>
                onSettings({ ...settings, library_dir: e.target.value })
              }
            />
          </label>
          <label>
            Representation
            <select
              aria-label="Avatar representation"
              value={settings.representation}
              onChange={(e) =>
                onSettings({ ...settings, representation: e.target.value })
              }
            >
              <option value="">Pack default</option>
              {view.catalog.find((p) => p.id === settings.pack)?.representations.map((r) => (
                  <option key={r} value={r}>{view.catalog.find(p => p.id === settings.pack)?.labels?.[r] || r}</option>
                ))}
            </select>
          </label>
          <label>Accent color
            <input aria-label="Avatar accent color" type="color" value={settings.accent || "#5b8fff"}
              onChange={(e) => onSettings({ ...settings, accent: e.target.value })} />
          </label>
          <label>Output size
            <select aria-label="Avatar output resolution" value={`${settings.width}x${settings.height}`}
              onChange={(e) => { const [width,height] = e.target.value.split("x").map(Number); onSettings({ ...settings, width, height }); }}>
              {["64x64","128x128","256x256","512x512","480x320","640x480","1280x720"].map(size => <option key={size} value={size}>{size.replace("x", " × ")}</option>)}
              <option value={`${settings.width}x${settings.height}`}>Current: {settings.width} × {settings.height}</option>
            </select>
          </label>
          <label>Width (px)<input aria-label="Avatar output width" type="number" min={16} max={2048} value={settings.width}
            onChange={e => onSettings({ ...settings, width: Number(e.target.value) })} /></label>
          <label>Height (px)<input aria-label="Avatar output height" type="number" min={16} max={2048} value={settings.height}
            onChange={e => onSettings({ ...settings, height: Number(e.target.value) })} /></label>
          {view.stream_url && <button onClick={() => navigator.clipboard.writeText(view.stream_url!).catch(e => setError(String(e)))}>Copy local stream URL</button>}
          <button onClick={() => save(settings)}>Apply avatar</button>
        </div>
      )}
      {view.url ? (
        <>
          {view.renderer_url && (
            <iframe
              title="Avatar renderer source"
              aria-hidden="true"
              tabIndex={-1}
              className="avatar-source"
              src={view.renderer_url}
            />
          )}
          <iframe title="Avatar renderer" src={view.url} />
        </>
      ) : (
        <div className="avatar-empty">
          <p>
            {view.error ||
              "Choose your avatar library to show the robot’s face."}
          </p>
          <button onClick={() => setSetup(true)}>Configure avatar</button>
        </div>
      )}
      {(error || view.status) && <p role="alert">{error || view.status}</p>}
      <footer>
        <span className="avatar-dot" />
        {settings.pack} · {status}
        {view.url && <a href={view.url} target="_blank" rel="noreferrer">Open output ↗</a>}
      </footer>
    </section>
  );
}
