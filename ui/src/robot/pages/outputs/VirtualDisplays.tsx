// Virtual displays, as cards beside the hardware panel: each shows the avatar on stage, can be renamed, popped out
// as a window, or removed.
import { useEffect, useState } from 'react';
import { usePageVisible } from '../../StreamView.tsx';
import { added, canStartUp, closeWindow, load, openWindows, popOut, save, setStartup, SIZES, startupDisplays, type VirtualDisplay } from './virtualDisplays.ts';

export function VirtualDisplays({ viewer, why }: { viewer: string; why: string }) {
  const [rows, setRows] = useState(load), [size, setSize] = useState(512), visible = usePageVisible();
  const [out, setOut] = useState<string[]>([]), [atStart, setAtStart] = useState<string[]>([]);
  const keep = (next: VirtualDisplay[]) => setRows(save(next));
  useEffect(() => {
    // Windows are opened and closed outside this page (the avatar view's button, the window's own close button).
    const read = () => { setRows(load()); openWindows().then(setOut, () => undefined); startupDisplays().then(setAtStart, () => undefined); };
    read(); const timer = setInterval(read, 2000);
    return () => clearInterval(timer);
  }, []);
  return (
    <>
      {rows.map(d => (
        <article key={d.id} className="output-card">
          <div className="screen">{viewer && visible ? <iframe src={viewer} title={`${d.name}: the avatar`} /> : <p>{why}</p>}</div>
          <div className="about">
            <input aria-label="Display name" value={d.name} maxLength={40} onChange={e => keep(rows.map(r => (r.id === d.id ? { ...r, name: e.target.value } : r)))} />
            <span>{out.includes(d.id) ? 'Open in a window' : 'Virtual'} · {d.size} × {d.size}</span>
          </div>
          {canStartUp() ? <label className="startup"><input type="checkbox" checked={atStart.includes(d.id)}
            onChange={e => void (e.target.checked && !out.includes(d.id) ? popOut(d) : Promise.resolve()).then(() => setStartup(d, e.target.checked)).then(setAtStart, () => undefined)} />
            Open at startup, where I leave it</label> : null}
          <div className="actions">
            {out.includes(d.id)
              ? <button className="ghost" onClick={() => void closeWindow(d.id).then(() => setOut(out.filter(id => id !== d.id)))}>Close window</button>
              : <button className="ghost" onClick={() => void popOut(d).then(() => openWindows().then(setOut))}>Pop out</button>}
            <button className="ghost" onClick={() => { void setStartup(d, false); void closeWindow(d.id); keep(rows.filter(r => r.id !== d.id)); }}>Remove</button>
          </div>
        </article>))}
      <form className="output-card output-new" onSubmit={e => { e.preventDefault(); keep(added(rows, size)); }}>
        <b>New virtual display</b>
        <p>A window onto the avatar, in this page or popped out onto any monitor. It stays open when this window is closed.</p>
        <label>Size <select value={size} onChange={e => setSize(+e.target.value)}>{SIZES.map(s => <option key={s} value={s}>{s} × {s}</option>)}</select></label>
        <button className="ghost">Add display</button>
      </form>
    </>
  );
}
