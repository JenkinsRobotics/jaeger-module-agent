// Outputs: virtual players. Each shows a look of any pack on a stream of its own, in the page or popped out as a
// window. None of them is the avatar: what the agent speaks through, and what the hardware shows, does not change.
import { useEffect, useState } from 'react';
import { closePlayer, looks as loadLooks, openPlayer, players as loadPlayers, Refused, type Look, type Player } from '../../players.ts';
import { HardwareCard } from './HardwareCard.tsx';
import { PlayerCard } from './PlayerCard.tsx';
import './outputs.css';

const SIZES = [64, 128, 256, 512];

export function Outputs() {
  const [looks, setLooks] = useState<Look[]>([]);
  const [players, setPlayers] = useState<Player[]>([]);
  const [pack, setPack] = useState(''), [look, setLook] = useState(''), [size, setSize] = useState(256);
  const [note, setNote] = useState(''), [opening, setOpening] = useState(false);

  const refresh = () => loadPlayers().then(setPlayers, e => setNote(String(e.message)));
  useEffect(() => {
    loadLooks().then(all => { const bodies = all.filter(l => l.body); setLooks(bodies); setPack(p => p || bodies[0]?.pack || ''); }, e => setNote(String(e.message)));
    refresh();
    const t = setInterval(refresh, 2000);   // a look's status and what it offers arrive after its page has loaded
    return () => clearInterval(t);
  }, []);

  const packs = [...new Set(looks.map(l => l.pack))], ofPack = looks.filter(l => l.pack === pack);
  const chosen = ofPack.find(l => l.key === look) ?? ofPack[0];
  const open = async () => {
    if (!chosen) return;
    setOpening(true); setNote('');
    try { await openPlayer(`${chosen.pack}/${chosen.key}`, size); await refresh(); }
    catch (e) { setNote(e instanceof Refused ? e.message : String(e)); }
    setOpening(false);
  };
  const close = (id: string) => closePlayer(id).then(refresh, e => setNote(String(e.message)));

  return (
    <div className="outputs">
      <header>
        <h2>Outputs</h2>
        <p>Virtual players show any look on a stream of its own. They never change the avatar the agent and the hardware use.</p>
      </header>
      <form className="open-player" onSubmit={e => { e.preventDefault(); open(); }}>
        <label>Avatar<select value={pack} onChange={e => { setPack(e.target.value); setLook(''); }}>{packs.map(p => <option key={p}>{p}</option>)}</select></label>
        <label>Look<select value={chosen?.key ?? ''} onChange={e => setLook(e.target.value)}>{ofPack.map(l => <option key={l.key} value={l.key}>{l.key.replaceAll('_', ' ')} · {l.adapter}</option>)}</select></label>
        <label>Size<select value={size} onChange={e => setSize(+e.target.value)}>{SIZES.map(s => <option key={s} value={s}>{s} × {s}</option>)}</select></label>
        <button className="primary" disabled={!chosen || opening}>{opening ? 'Opening…' : 'Open player'}</button>
        {note ? <p className="note" role="alert">{note}</p> : null}
      </form>
      <div className="players">
        <HardwareCard />
        {players.map(p => <PlayerCard key={p.id} player={p} onClose={() => close(p.id)} onNote={setNote} />)}
      </div>
      {players.length ? null : <p className="empty">No players are open. Pick an avatar and a look above.</p>}
    </div>
  );
}
