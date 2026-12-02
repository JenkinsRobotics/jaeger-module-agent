// Virtual displays, as cards beside the hardware panel: each shows the avatar on stage, can be renamed, popped out
// as a window, or removed.
import { useState } from 'react';
import { usePageVisible } from '../../StreamView.tsx';
import { added, load, popOut, save, SIZES, type VirtualDisplay } from './virtualDisplays.ts';

export function VirtualDisplays({ viewer, why }: { viewer: string; why: string }) {
  const [rows, setRows] = useState(load), [size, setSize] = useState(512), visible = usePageVisible();
  const keep = (next: VirtualDisplay[]) => setRows(save(next));
  return (
    <>
      {rows.map(d => (
        <article key={d.id} className="output-card">
          <div className="screen">{viewer && visible ? <iframe src={viewer} title={`${d.name}: the avatar`} /> : <p>{why}</p>}</div>
          <div className="about">
            <input aria-label="Display name" value={d.name} maxLength={40} onChange={e => keep(rows.map(r => (r.id === d.id ? { ...r, name: e.target.value } : r)))} />
            <span>Virtual · {d.size} × {d.size}</span>
          </div>
          <div className="actions">
            <button className="ghost" disabled={!viewer} onClick={() => popOut(d, viewer)}>Pop out</button>
            <button className="ghost" onClick={() => keep(rows.filter(r => r.id !== d.id))}>Remove</button>
          </div>
        </article>))}
      <form className="output-card output-new" onSubmit={e => { e.preventDefault(); keep(added(rows, size)); }}>
        <b>New virtual display</b>
        <p>A window onto the avatar, in this page or popped out. It shows what the agent wears and never changes it.</p>
        <label>Size <select value={size} onChange={e => setSize(+e.target.value)}>{SIZES.map(s => <option key={s} value={s}>{s} × {s}</option>)}</select></label>
        <button className="ghost">Add display</button>
      </form>
    </>
  );
}
