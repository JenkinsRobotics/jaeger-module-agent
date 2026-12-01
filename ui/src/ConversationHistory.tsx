import { useEffect, useRef, useState } from "react";
import { Icon } from "./app-shell/AppShell";

export type ConversationSummary = {id: string; title: string; created: number; updated: number; turns: number};

export function ConversationHistory({conversations, selected, busy, onSelect, onNew, onClose}: {
  conversations: ConversationSummary[]; selected?: string; busy: boolean;
  onSelect: (id: string) => void; onNew: () => void; onClose: () => void;
}) {
  const [query, setQuery] = useState("");
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const previous = document.querySelector<HTMLButtonElement>('button[aria-controls="conversation-history"]');
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {event.preventDefault(); close.current();}
    };
    document.addEventListener("keydown", escape);
    return () => {document.removeEventListener("keydown", escape); previous?.focus();};
  }, []);
  const found = conversations.filter(c => c.title.toLowerCase().includes(query.trim().toLowerCase()));
  return <aside className="conversation-history" id="conversation-history" aria-label="Conversation history">
    <header><strong>Chats</strong><button aria-label="Close history" onClick={onClose}><Icon name="close" /></button></header>
    <button className="history-new" disabled={busy} onClick={onNew}><Icon name="edit" />New chat</button>
    <input type="search" autoFocus aria-label="Search conversations" placeholder="Search chats" value={query} onChange={e => setQuery(e.target.value)} />
    <span className="history-caption">Recent conversations</span>
    <nav aria-label="Saved conversations">
      {found.map(c => <button key={c.id} aria-current={selected === c.id ? "page" : undefined} disabled={busy}
        title={c.title} onClick={() => onSelect(c.id)}>
        <span>{c.title}</span><small>{new Date(c.updated * 1000).toLocaleDateString(undefined, {month:"short", day:"numeric"})}</small>
      </button>)}
      {!found.length && <p className="dim">{query ? "No matching chats" : "Your conversations will appear here."}</p>}
    </nav>
  </aside>;
}
