/** On the avatar view: turn her (front, three-quarter, side, back) and show her whole body, folded into one icon. */
import { FloatGroup } from "./FloatGroup";
import type { AvatarToolsState } from "./useAvatarTools";

const TURNS: [number, string, string][] = [[0, "F", "Front"], [0.65, "¾", "Three-quarter"], [1.5708, "S", "Side"], [3.14159, "B", "Back"]];

export function AvatarViews({ tools }: { tools: AvatarToolsState }) {
  const view = tools.view;
  if (!view || !(view.can?.turn || view.can?.full)) return null;
  return <FloatGroup id="avatar-views" icon="frame" label="Turn the character">
    {view.can?.turn ? TURNS.map(([turn, short, name]) =>
      <button key={name} type="button" title={name} aria-label={`${name} view`} aria-pressed={Math.abs(view.turn - turn) < 0.01} onClick={() => tools.frame({ turn })}>{short}</button>) : null}
    {view.can?.full ? <button type="button" title="Whole body" aria-label="Whole body" aria-pressed={view.full} onClick={() => tools.frame({ full: !view.full })}>Full</button> : null}
  </FloatGroup>;
}
