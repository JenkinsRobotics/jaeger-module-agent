// Home: the avatar on the stage, the conversation beside it, and what the agent is doing. The stage is a reader of
// the avatar's stream, as a hardware display is.
import { Activity, type ActivityEvent } from '../../Activity';
import { usePageVisible } from '../StreamView';
import { type RefObject } from 'react';
import { Chat } from '../Chat.tsx';
import type { Config, Health } from '../agent.ts';
import type { Chat as ChatState } from '../chat.ts';
import { StageControls } from './StageControls.tsx';

export type Seen = ActivityEvent;
type Props = {
  cfg: Config; chat: ChatState; health: Health | null; seen: Seen[]; mic: boolean | null; stage: RefObject<HTMLIFrameElement>;
  tab: string; onTab: (tab: string) => void; onSend: (text: string) => void; onStop: () => void; onNew: () => void; onMic: () => void;
};

export function Home({ cfg, chat, health: h, seen, mic, stage, tab, onTab, onSend, onStop, onNew, onMic }: Props) {
  const visible = usePageVisible();
  const tabs = ['Agentic', ...cfg.tabs.map(t => t.name)];
  return (
    <div className={`panes ${cfg.stage ? 'with-stage' : ''}`}>
      {cfg.stage ? <section className="pane stage">{visible && <iframe ref={stage} src={cfg.stage} allow="microphone; camera; autoplay" title="Stage" />}<StageControls onStop={onStop} /></section> : null}
      <section className="pane"><Chat name={cfg.name} chat={chat} suggestions={cfg.suggestions} mic={mic} onSend={onSend} onStop={onStop} onNew={onNew} onMic={onMic} /></section>
      <aside className="pane side">
        <nav className="tabs">{tabs.map(t => <button key={t} className={t === tab ? 'on' : ''} onClick={() => onTab(t)}>{t}</button>)}</nav>
        {tab === 'Agentic' ? (
          <div className="agentic">
            <h3>Agent</h3>
            <dl>
              <dt>Brain</dt><dd>{h?.brain ?? '—'}</dd>
              <dt>Voice</dt><dd>{h?.voice ?? '—'}</dd>
              <dt>Hearing</dt><dd>{h?.hearing || (h?.ears ? 'on' : '—')}</dd>
              {h?.why ? <><dt>Why</dt><dd>{h.why}</dd></> : null}
            </dl>
            <Activity events={[...seen].reverse()} />
          </div>
        ) : <iframe className="tab-page" src={cfg.tabs.find(t => t.name === tab)?.url} title={tab} />}
      </aside>
    </div>
  );
}
