// Avatar library: every shipped pack and its looks. A look can be opened in a virtual player now, or chosen as the
// avatar Mochi wears from its next start.
import { useEffect, useState } from 'react';
import { saveSettings, settings as loadSettings } from '../../avatar.ts';
import { looks as loadLooks, openPlayer, Refused, type Look } from '../../players.ts';
import './library.css';

export function Library({ onOpened }: { onOpened: () => void }) {
  const [looks, setLooks] = useState<Look[]>([]), [find, setFind] = useState(''), [note, setNote] = useState(''), [worn, setWorn] = useState('');
  useEffect(() => { loadLooks().then(setLooks, e => setNote(String(e.message))); loadSettings().then(r => setWorn(r.settings.player.avatar ?? ''), () => undefined); }, []);
  const packs = [...new Set(looks.map(l => l.pack))].filter(p => p.includes(find.trim().toLowerCase()));
  const play = (l: Look) => openPlayer(`${l.pack}/${l.key}`, 256).then(onOpened, e => setNote(e instanceof Refused ? e.message : String(e)));
  const [changing, setChanging] = useState(false);
  const wear = async (l: Look) => {
    setChanging(true); setNote('Changing avatar… The local model may need to prepare its new voice and persona.');
    try {
    const name = `${l.pack}/${l.key}`, reply = await saveSettings({ player: { avatar: name } });
    if (reply.error) return setNote(reply.error);
    setWorn(name); setNote(`${name} is the avatar now. The primary agent keeps running.`);
    } catch (e) { setNote(e instanceof Error ? e.message : String(e)); }
    finally { setChanging(false); }
  };
  return (
    <div className="library">
      <header><h2>Avatar library</h2><p>{packs.length} of {new Set(looks.map(l => l.pack)).size} packs · {looks.length} looks. Packs are made in Jaeger Avatar and copied here unchanged.</p>
        <input type="search" placeholder="Find a pack" value={find} onChange={e => setFind(e.target.value)} aria-label="Find a pack" /></header>
      {note ? <p className="note" role="status">{note}</p> : null}
      <div className="packs">{packs.map(p => (
        <article key={p}><h3>{p.replaceAll('_', ' ')}</h3>
          <ul>{looks.filter(l => l.pack === p).map(l => (
            <li key={l.key}>
              <span><b>{l.key ? l.key.replaceAll('_', ' ') : 'unreadable'}</b><small>{l.adapter || l.reason}</small></span>
              {l.body ? <span className="do">
                <button className="ghost" onClick={() => play(l)}>Play</button>
                <button className="ghost" disabled={changing || worn === `${l.pack}/${l.key}`} onClick={() => wear(l)}>{worn === `${l.pack}/${l.key}` ? 'Avatar' : 'Wear'}</button>
              </span> : <small title={l.reason}>not a body</small>}
            </li>))}</ul>
        </article>))}</div>
    </div>
  );
}
