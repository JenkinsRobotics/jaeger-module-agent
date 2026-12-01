// One virtual player: its stream, what it can be told, and the buttons to pop it out or close it.
import { control, popOut, Refused, type Player } from '../../players.ts';

import { usePageVisible } from '../../StreamView';

type Props = { player: Player; onClose: () => void; onNote: (text: string) => void };

export function PlayerCard({ player, onClose, onNote }: Props) {
  const visible = usePageVisible();
  const tell = (op: string, value: string) => control(player.id, op, value).then(r => { if (!r.ok) onNote(r.error ?? 'The look refused that.'); }, e => onNote(e instanceof Refused ? e.message : String(e)));
  const feelings = player.offers.emotions, moves = [...player.offers.reactions, ...player.offers.actions];
  return (
    <article className="player">
      <div className="screen">{visible && <iframe src={player.viewer} title={`${player.look} stream`} />}</div>
      <div className="about"><b>{player.look}</b><span>{player.size} × {player.size} · {player.fps} fps</span></div>
      {player.status ? <p className="status" role="alert">{player.status}</p> : null}
      {feelings.length > 1 ? <div className="tell" aria-label="Emotions">{feelings.map(f => <button key={f} onClick={() => tell('emotion', f)}>{f}</button>)}</div> : null}
      {moves.length ? <div className="tell" aria-label="Moves">{player.offers.reactions.map(r => <button key={r} onClick={() => tell('reaction', r)}>{r}</button>)}{player.offers.actions.map(a => <button key={a} onClick={() => tell('act', a)}>{a}</button>)}</div> : null}
      <div className="actions">
        <button className="ghost" onClick={() => popOut(player).catch(e => onNote(String(e.message)))}>Pop out</button>
        <button className="ghost" onClick={onClose}>Close</button>
      </div>
    </article>
  );
}
