// Avatar library: every shipped pack as a gallery or a list. The Details panel beside it shows the chosen pack, where
// a look can be opened in a virtual player or worn as the avatar.
import { useEffect, useState } from 'react';
import { saveSettings, settings as loadSettings } from '../../avatar.ts';
import { looks as loadLooks, openPlayer, Refused, type Look } from '../../players.ts';
import { arrange, packs as loadPacks, shelve, type Kind, type Pack, type Sort } from '../../packs.ts';
import { Icon } from '../../../app-shell/AppShell';
import { BarMenu } from './BarMenu.tsx';
import { PackDetails } from './PackDetails.tsx';
import { PackGallery } from './PackGallery.tsx';
import { PackList } from './PackList.tsx';
import './library.css';

const KINDS: [Kind, string][] = [['all', 'All'], ['3d', '3D'], ['2d', '2D'], ['led', 'LED']];
const SORTS: [Sort['by'], string][] = [['name', 'Name'], ['version', 'Version'], ['looks', 'Looks']];
type View = 'gallery' | 'list';

export function Library({ onOpened }: { onOpened: () => void }) {
  const [looks, setLooks] = useState<Look[]>([]), [rows, setRows] = useState<Pack[]>([]), [note, setNote] = useState(''), [worn, setWorn] = useState('');
  const [find, setFind] = useState(''), [kind, setKind] = useState<Kind>('all'), [sort, setSort] = useState<Sort>({ by: 'name', down: false });
  const [view, setView] = useState<View>(() => (localStorage.getItem('library-view') === 'list' ? 'list' : 'gallery'));
  const [details, setDetails] = useState(() => localStorage.getItem('library-details') !== '0');
  const [chosen, setChosen] = useState(''), [changing, setChanging] = useState(false);
  useEffect(() => {
    loadLooks().then(setLooks, e => setNote(String(e.message)));
    loadPacks().then(setRows, () => undefined);   // without it the packs still list, by folder name
    loadSettings().then(r => setWorn(r.settings.player.avatar ?? ''), () => undefined);
  }, []);
  const shelf = shelve(rows, looks), shown = arrange(shelf, find, kind, sort), open = shelf.find(p => p.pack === chosen);
  const show = (v: View) => { setView(v); localStorage.setItem('library-view', v); };
  const play = (l: Look) => openPlayer(`${l.pack}/${l.key}`, 256).then(onOpened, e => setNote(e instanceof Refused ? e.message : String(e)));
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
      <div className="library-bar">
        <div className="chips" role="group" aria-label="Kind of look">{KINDS.map(([k, label]) => (
          <button key={k} aria-pressed={kind === k} onClick={() => setKind(k)}>{label}</button>))}</div>
        <input type="search" placeholder="Filter by name or author" value={find} onChange={e => setFind(e.target.value)} aria-label="Filter packs" />
        <span className="library-tools">
          <span className="library-count">{shown.length} of {shelf.length} packs</span>
          <BarMenu label="Sort" icon="layers" text="Sort" value={sort.by} options={SORTS.map(([id, label]) => ({ id, label }))} onChoose={by => setSort({ by, down: false })} />
          <BarMenu label="View" icon={view === 'list' ? 'list' : 'dashboard'} value={view} onChoose={show}
            options={[{ id: 'gallery', label: 'Gallery view', icon: 'dashboard' }, { id: 'list', label: 'List view', icon: 'list' }]} />
          <button className="bar-button" aria-pressed={details} onClick={() => { setDetails(!details); localStorage.setItem('library-details', details ? '0' : '1'); }}><Icon name="sidebar-right" /><span>Details</span></button>
        </span>
      </div>
      {note ? <p className="note" role="status">{note}</p> : null}
      <div className="library-body">
        <div className="library-main">
          {view === 'gallery'
            ? <PackGallery packs={shown} chosen={chosen} worn={worn} onChoose={setChosen} />
            : <PackList packs={shown} chosen={chosen} worn={worn} sort={sort} onSort={setSort} onChoose={setChosen} />}
          {looks.length && !shown.length ? <p className="library-none">No pack matches.</p> : null}
        </div>
        {details ? <aside className="pack-details" aria-label="Details">
          {open ? <PackDetails pack={open} worn={worn} changing={changing} onPlay={play} onWear={wear} />
            : <p className="pack-nothing"><Icon name="character" />Select a pack to see its details.</p>}
        </aside> : null}
      </div>
    </div>
  );
}
