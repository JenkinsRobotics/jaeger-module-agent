/** The header's panel menu: square or rounded panels, which views sit beside the conversation, and their order. */
import { Icon, Row } from "../app-shell/AppShell";
import type { PanelLook } from "./layout";

export type PanelChoice = { id: string; title: string; icon: string; shown: boolean; toggle?: () => void };

export function PanelMenu({ look, setLook, panels, move }: {
  look: PanelLook; setLook: (look: PanelLook) => void; panels: PanelChoice[]; move: (id: string, by: -1 | 1, shown: string[]) => void;
}) {
  const shown = panels.filter(p => p.shown).map(p => p.id);
  return <>
    <div className="nx-pop-head">Panel style</div>
    <Row item={{ id: "panels-square", label: "Squared, edge to edge", icon: "sidebar", pressed: look === "square", onSelect: () => setLook("square") }} />
    <Row item={{ id: "panels-rounded", label: "Rounded cards", icon: "frame", pressed: look === "rounded", onSelect: () => setLook("rounded") }} />
    <span className="nx-sep" />
    <div className="nx-pop-head">Panels, left to right</div>
    {panels.map(p => <div className="panel-choice" key={p.id}>
      <Row item={{ id: `panel-${p.id}`, label: p.title, icon: p.icon, pressed: p.shown, disabled: !p.toggle, onSelect: p.toggle }} />
      <button type="button" aria-label={`Move ${p.title} left`} title="Move left" disabled={!p.shown || shown[0] === p.id} onClick={() => move(p.id, -1, shown)}><Icon name="chevron-left" /></button>
      <button type="button" aria-label={`Move ${p.title} right`} title="Move right" disabled={!p.shown || shown[shown.length - 1] === p.id} onClick={() => move(p.id, 1, shown)}><Icon name="chevron-right" /></button>
    </div>)}
  </>;
}
