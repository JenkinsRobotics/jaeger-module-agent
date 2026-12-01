// The chat, in the manner of Claude's: her replies as plain text on the page, the person's in a soft block on the right,
// tool calls folded under a reply, one composer pinned at the bottom.
import { useEffect, useRef, useState } from 'react';
import type { Chat as ChatState, Message } from './chat.ts';

type Props = {
  name: string; chat: ChatState; suggestions: string[]; mic: boolean | null;
  onSend: (text: string) => void; onStop: () => void; onNew: () => void; onMic: () => void;
};

function Tools({ m }: { m: Message }) {
  if (!m.tools.length) return null;
  return (
    <details className="tools">
      <summary>{m.tools.length === 1 ? `Used ${m.tools[0].name}` : `Used ${m.tools.length} tools`}</summary>
      <ul>{m.tools.map((t, i) => <li key={i}><b>{t.name}</b>{t.detail ? <code>{t.detail}</code> : null}</li>)}</ul>
    </details>
  );
}

function Reply({ m }: { m: Message }) {
  const [copied, setCopied] = useState(false);
  const copy = () => navigator.clipboard?.writeText(m.text).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1200); });
  return (
    <div className="msg agent">
      <Tools m={m} />
      {m.text ? <div className="text">{m.text}{m.open ? <span className="caret" /> : null}</div> : null}
      {!m.open && m.text ? <button className="copy" onClick={copy}>{copied ? 'Copied' : 'Copy'}</button> : null}
    </div>
  );
}

export function Chat({ name, chat, suggestions, mic, onSend, onStop, onNew, onMic }: Props) {
  const [draft, setDraft] = useState('');
  const list = useRef<HTMLDivElement>(null), box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { list.current?.scrollTo({ top: list.current.scrollHeight, behavior: 'smooth' }); }, [chat.messages]);
  useEffect(() => { const t = box.current; if (t) { t.style.height = 'auto'; t.style.height = `${Math.min(t.scrollHeight, 200)}px`; } }, [draft]);

  const send = (text = draft) => { if (!text.trim() || chat.busy) return; onSend(text.trim()); setDraft(''); };
  const waiting = chat.busy && !chat.messages.some(m => m.role === 'assistant' && m.open && m.text);

  return (
    <div className="chat">
      <div className="chat-head">
        <div><b>{name}</b><span className={`dot ${chat.busy ? 'busy' : ''}`} />{chat.status}</div>
        <button className="ghost" onClick={onNew}>New chat</button>
      </div>
      <div className="messages" ref={list}>
        <div className="column">
          {chat.messages.length === 0 ? (
            <div className="hello">
              <h2>Talk with {name}</h2>
              <p>Type below{mic !== null ? ', or turn on the mic and speak' : ''}.</p>
              <div className="chips">{suggestions.map(s => <button key={s} onClick={() => send(s)}>{s}</button>)}</div>
            </div>
          ) : chat.messages.map((m, i) =>
            m.role === 'user' ? <div key={i} className="msg user"><div className="text">{m.text}</div></div>
            : m.role === 'note' ? <div key={i} className="msg note">{m.text}</div>
            : <Reply key={i} m={m} />)}
          {waiting ? <div className="msg agent thinking"><span /><span /><span /> {chat.status}</div> : null}
        </div>
      </div>
      <div className="composer-wrap">
        <div className="composer">
          <textarea ref={box} rows={1} value={draft} placeholder={`Message ${name}`}
            onChange={e => setDraft(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } }} />
          <div className="composer-row">
            {mic !== null ? <button className={`ghost mic ${mic ? 'on' : ''}`} onClick={onMic}>{mic ? 'Mic on' : 'Mic'}</button> : <span />}
            {chat.busy
              ? <button className="send stop" title="Stop" onClick={onStop}>■</button>
              : <button className="send" title="Send" disabled={!draft.trim()} onClick={() => send()}>↑</button>}
          </div>
        </div>
      </div>
    </div>
  );
}
