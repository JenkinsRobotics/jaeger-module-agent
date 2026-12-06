/** On the avatar view: the looks this avatar's pack has (3D, 2D, KIN and so on), folded into one icon. Choosing one wears it. */
import { FloatGroup } from "./FloatGroup";

type Pack = { representations: string[]; labels?: Record<string, string>; default_representation: string };

export function AvatarLooks({ pack, current, busy, onChoose }: { pack?: Pack; current: string; busy: boolean; onChoose: (look: string) => void }) {
  if (!pack || pack.representations.length < 2) return null;
  const worn = current || pack.default_representation;
  const name = (look: string) => { const label = pack.labels?.[look]; return label && label !== look ? label : look.replace(/_demo$/, "").replace(/_/g, " "); };
  return <FloatGroup id="avatar-looks" icon="layers" label="Looks of this avatar">
    {pack.representations.map(look => <button key={look} type="button" disabled={busy} aria-pressed={look === worn} onClick={() => onChoose(look)}>{name(look)}</button>)}
  </FloatGroup>;
}
