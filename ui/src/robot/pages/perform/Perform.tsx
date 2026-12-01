// Perform: a scene for the avatar on stage. The steps are the agent's own (say, wait, hold, on, emotion, action,
// look, listen); she performs them with her voice and body, and the stage on Home shows it.
import { useEffect, useState } from 'react';
import { call, said } from '../../api.ts';
import '../pages.css';

type Row = { path: string; kind: string };

export function Perform({ go }: { go: (id: string) => void }) {
  const [scenes, setScenes] = useState<Row[]>([]), [script, setScript] = useState('say: Hello! I am on stage.\nemotion: joy\nwait: 1\nsay: That was a scene.'), [note, setNote] = useState('');
  useEffect(() => { call<Row[]>('texts').then(rows => setScenes(rows.filter(r => r.kind === 'scene')), e => setNote(said(e))); }, []);
  const load = (path: string) => call<{ text: string }>(`texts/file?path=${encodeURIComponent(path)}`).then(r => setScript(r.text), e => setNote(said(e)));
  const perform = () => call('perform', { script }).then(() => go('home'), e => setNote(said(e)));
  return (
    <div className="tool-page">
      <header><h2>Perform</h2><p>A scene for the avatar on stage: one step a line. She performs it with her voice and body.</p></header>
      {note ? <p className="note" role="alert">{note}</p> : null}
      <div className="panel">
        {scenes.length ? <div className="row" style={{ marginBottom: 10 }}>Saved scenes {scenes.map(s => <button key={s.path} className="ghost" onClick={() => load(s.path)}>{s.path.split('/').pop()}</button>)}</div> : null}
        <textarea value={script} onChange={e => setScript(e.target.value)} spellCheck={false} aria-label="Scene steps" />
        <div className="row" style={{ marginTop: 10 }}><button className="primary" onClick={perform}>Perform</button><button className="ghost" onClick={() => call('agent/interrupt', {}).catch(() => undefined)}>Stop</button></div>
      </div>
    </div>
  );
}
