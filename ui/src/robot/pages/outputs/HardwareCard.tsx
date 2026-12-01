// The hardware output: the avatar's stream as the panel receives it, with the panel's own size, levels and colour
// order applied. Virtual players never arrive here.
import { useEffect, useState } from 'react';
import { settings as load, type Panel } from '../../avatar.ts';
import { StreamView } from '../../StreamView.tsx';

export function HardwareCard() {
  const [panel, setPanel] = useState<Panel | null>(null);
  useEffect(() => { const tick = () => load().then(r => setPanel(r.settings.panel), () => undefined); tick(); const t = setInterval(tick, 3000); return () => clearInterval(t); }, []);
  if (!panel) return null;
  return (
    <article className="player hardware">
      <div className="screen"><StreamView url="hardware/stream" order={panel.order} label="Hardware panel" /></div>
      <div className="about"><b>Hardware panel</b><span>{panel.width} × {panel.height} · {panel.order}</span></div>
      <p className="hint">What a display driver reads at <code>/hardware/stream</code>: the avatar on stage, converted for the panel (brightness {panel.brightness}, gamma {panel.gamma}). Change the panel in Settings.</p>
    </article>
  );
}
