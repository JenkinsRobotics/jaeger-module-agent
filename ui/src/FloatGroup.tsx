/** One floating icon that opens into its buttons and closes back to the icon (as Aether CAD's viewport controls do). It remembers which way it was left. */
import { useState, type ReactNode } from "react";
import { Icon } from "./app-shell/AppShell";
import "./float-group.css";

export function FloatGroup({ id, icon, label, children }: { id: string; icon: string; label: string; children: ReactNode }) {
  const key = `float-group-${id}`;
  const [open, setOpen] = useState(() => localStorage.getItem(key) === "1");
  const toggle = () => { setOpen(!open); localStorage.setItem(key, open ? "0" : "1"); };
  return <div className="float-group" data-expanded={open} role="group" aria-label={label}>
    <button type="button" className="float-group-head" title={label} aria-label={label} aria-expanded={open} onClick={toggle}><Icon name={icon} /></button>
    <div className="float-group-items"><div>{children}</div></div>
  </div>;
}
