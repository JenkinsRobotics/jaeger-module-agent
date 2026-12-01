import { useEffect, useState } from "react";
import { Icon } from "./app-shell/AppShell";
import { AvatarTools } from "./AvatarTools";
import { api } from "./App";
export type AvatarSettings = {
  enabled: boolean;
  library_dir: string;
  pack: string;
  representation: string;
  accent: string;
  width: number;
  height: number;
  fps?: number;
  gpu?: "webgpu" | "webgl";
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
  onClose,
}: {
  settings: AvatarSettings;
  onSettings: (s: AvatarSettings) => void;
  onClose?: () => void;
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
    let active = true;
    let retry: ReturnType<typeof setTimeout>;
    const load = () => api<Snapshot>("/api/avatar")
      .then(next => { if (active) {setView(next);setError("");} })
      .catch(e => {
        if (active) {setError(String(e));retry=setTimeout(load,2500);}
      });
    void load();
    return () => {active=false;clearTimeout(retry);};
  }, [
    settings.pack,
    settings.representation,
    settings.library_dir,
    settings.enabled,
    settings.accent,
    settings.width,
    settings.height,
    settings.fps,
    settings.gpu,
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
        <iframe title="Avatar renderer" src={view.renderer_url || view.url} />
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
      {/* Floating over the foot of the avatar: its output in a window of its own, its settings, and closing the view. */}
      <div className="avatar-float" role="toolbar" aria-label="Avatar view controls">
        {view.url ? <button type="button" aria-label="Pop out the avatar output" title="Pop out the avatar output"
          onClick={() => window.open(view.url, "jaeger-avatar-output", "popup,width=560,height=600")}><Icon name="window" /></button> : null}
        <AvatarTools look={`${settings.pack}/${settings.representation}/${view.url}`} />
        <button type="button" aria-label="Configure avatar" title="Avatar settings" aria-expanded={setup} onClick={() => setSetup(!setup)}><Icon name="settings" /></button>
        {onClose ? <button type="button" aria-label="Close the avatar view" title="Close the avatar view" onClick={onClose}><Icon name="close" /></button> : null}
      </div>
    </section>
  );
}
