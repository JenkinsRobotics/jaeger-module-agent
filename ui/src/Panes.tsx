/** The page's panel manager: views side by side, edge to edge, with a divider that drags to resize them. */
import { useRef, useState, type PointerEvent, type ReactNode } from "react";
import { Icon } from "./app-shell/AppShell";

export type Pane = { id: string; title: string; content: ReactNode; onClose?: () => void };

const MIN = 0.15;      // the least share of the row a pane keeps while its neighbour is dragged wider

export function Panes({ id, panes }: { id: string; panes: Pane[] }) {
  const key = `panes-${id}`;
  const [weights, setWeights] = useState<Record<string, number>>(() => {
    try { return JSON.parse(localStorage.getItem(key) || "{}"); } catch { return {}; }
  });
  const row = useRef<HTMLDivElement>(null);
  const weight = (pane: Pane) => weights[pane.id] ?? 1;
  const total = panes.reduce((sum, pane) => sum + weight(pane), 0);
  // Dragging a divider moves width between the two panes it sits between; the others keep theirs.
  const drag = (left: Pane, right: Pane) => (down: PointerEvent<HTMLDivElement>) => {
    const width = row.current?.clientWidth || 1, start = down.clientX, a = weight(left), b = weight(right), least = total * MIN;
    const bar = down.currentTarget;
    bar.setPointerCapture(down.pointerId);
    let next = weights;
    const move = (e: globalThis.PointerEvent) => {
      const shift = Math.max(least - a, Math.min(b - least, ((e.clientX - start) / width) * total));
      next = { ...weights, [left.id]: a + shift, [right.id]: b - shift };
      setWeights(next);
    };
    const up = () => {
      bar.removeEventListener("pointermove", move); bar.removeEventListener("pointerup", up);
      try { localStorage.setItem(key, JSON.stringify(next)); } catch { /* a device preference only */ }
    };
    bar.addEventListener("pointermove", move); bar.addEventListener("pointerup", up);
  };
  return <div className="panes" ref={row}>
    {panes.map((pane, i) => <div key={pane.id} className="pane-slot" style={{ flex: `${weight(pane)} 1 0` }}>
      {i ? <div className="pane-split" role="separator" aria-orientation="vertical" aria-label={`Resize ${panes[i - 1].title} and ${pane.title}`} onPointerDown={drag(panes[i - 1], pane)} /> : null}
      <section className="pane" aria-label={pane.title}>
        {panes.length > 1 ? <header className="pane-head"><span>{pane.title}</span>
          {pane.onClose ? <button type="button" aria-label={`Close ${pane.title}`} title={`Close ${pane.title}`} onClick={pane.onClose}><Icon name="close" /></button> : null}
        </header> : null}
        <div className="pane-body">{pane.content}</div>
      </section>
    </div>)}
  </div>;
}
