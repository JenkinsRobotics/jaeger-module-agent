/** How the panels look and the order they sit in: a preference of this device. */
import { useEffect, useState } from "react";

export type PanelLook = "square" | "rounded";
const LOOK = "agent-panel-look", ORDER = "agent-panel-order";

/** `ids` in the saved order; ids never saved keep their given place after the saved ones. */
export const ordered = (ids: string[], saved: string[]) =>
  [...saved.filter(id => ids.includes(id)), ...ids.filter(id => !saved.includes(id))];

/** `order` with `id` one place earlier (-1) or later (1), stepping over ids not in `shown`. */
export function moved(order: string[], id: string, by: -1 | 1, shown: string[] = order) {
  const at = order.indexOf(id);
  let to = at + by;
  while (order[to] !== undefined && !shown.includes(order[to])) to += by;
  if (at < 0 || order[to] === undefined) return order;
  const next = [...order]; [next[at], next[to]] = [next[to], next[at]];
  return next;
}

const read = <T,>(key: string, fallback: T): T => { try { return JSON.parse(localStorage.getItem(key) || "") ?? fallback; } catch { return fallback; } };
const keep = (key: string, value: unknown) => { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* a device preference only */ } };

export function usePanelLayout(ids: string[]) {
  const [look, setLook] = useState<PanelLook>(() => read<PanelLook>(LOOK, "square") === "rounded" ? "rounded" : "square");
  const [saved, setSaved] = useState<string[]>(() => { const v = read<unknown>(ORDER, []); return Array.isArray(v) ? v.filter(x => typeof x === "string") : []; });
  useEffect(() => { document.documentElement.dataset.panels = look; }, [look]);
  const order = ordered(ids, saved);
  return {
    look, order,
    setLook: (next: PanelLook) => { setLook(next); keep(LOOK, next); },
    move: (id: string, by: -1 | 1, shown?: string[]) => { const next = moved(order, id, by, shown); setSaved(next); keep(ORDER, next); },
  };
}
