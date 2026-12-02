// Outputs: where this robot shows and sounds. Displays are the hardware panel and any virtual displays, all showing
// the avatar the agent wears; sound is the speaker and microphone in use. Trying out a pack is the Pack demo page.
import { useEffect, useState } from 'react';
import { api } from '../../../api';
import { HardwareCard } from './HardwareCard.tsx';
import { SoundOutputs } from './SoundOutputs.tsx';
import { VirtualDisplays } from './VirtualDisplays.tsx';
import './outputs.css';

type AvatarView = { enabled: boolean; url: string; renderer_url?: string; error: string; pack: string; representation: string; width: number; height: number };

export function Outputs({ go }: { go: (id: string) => void }) {
  const [view, setView] = useState<AvatarView>();
  useEffect(() => {
    const read = () => api<AvatarView>('/api/avatar').then(setView, () => undefined);
    read(); const timer = setInterval(read, 5000);   // the avatar's address changes when it is changed or restarted
    return () => clearInterval(timer);
  }, []);
  const why = !view ? 'Waiting for the avatar…' : !view.enabled ? 'The avatar is turned off.' : view.error || 'The avatar has no stream yet.';
  return (
    <div className="outputs">
      <section>
        <h3>Displays</h3>
        <p className="hint">{view?.url ? `Showing ${view.pack}${view.representation ? ` / ${view.representation}` : ''} at ${view.width} × ${view.height}.` : why}</p>
        <div className="output-cards">
          <HardwareCard />
          {/* The avatar's own page, as the chat's avatar view shows it: it draws without another window open. */}
          <VirtualDisplays viewer={view?.renderer_url || view?.url || ''} why={why} />
        </div>
      </section>
      <section>
        <h3>Sound</h3>
        <SoundOutputs onChange={() => go('voice')} />
      </section>
    </div>
  );
}
