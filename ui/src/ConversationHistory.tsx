import { useEffect, useRef, useState } from "react";
import { Icon } from "./app-shell/AppShell";

export type ConversationSummary = {id: string; title: string; created: number; updated: number; turns: number};

/** The chats: in the shell's Chat panel. Floating, it takes the keyboard (search is focused, Escape shuts it and
 *  the focus goes back to the button that opened it). Docked, it is part of the window and takes nothing. */
export function ConversationHistory({conversations, selected, busy, onSelect, onNew, onClose, floating = true}: {
  conversations: ConversationSummary[]; selected?: string; busy: boolean;
  onSelect: (id: string) => void; onNew: () => void; onClose: () => void; floating?: boolean;
}) {
  const [query, setQuery] = useState("");
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    if (!floating) return;
    const previous = document.querySelector<HTMLButtonElement>('button[aria-controls="conversation-history"]');
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {event.preventDefault(); close.current();}
    };
    document.addEventListener("keydown", escape);
    return () => {document.removeEventListener("keydown", escape); previous?.focus();};
  }, [floating]);
  const found = conversations.filter(c => c.title.toLowerCase().includes(query.trim().toLowerCase()));
  return <aside className="conversation-history" id="conversation-history" aria-label="Conversation history">
    <button className="history-new" disabled={busy} onClick={onNew}><Icon name="edit" />New chat</button>
    <input type="search" autoFocus={floating} aria-label="Search conversations" placeholder="Search chats" value={query} onChange={e => setQuery(e.target.value)} />
    <span className="history-caption">Recent</span>
    <nav aria-label="Saved conversations">
      {found.map(c => <button key={c.id} aria-current={selected === c.id ? "page" : undefined} disabled={busy}
        title={c.title} onClick={() => onSelect(c.id)}>
        <span>{c.title}</span><small>{new Date(c.updated * 1000).toLocaleDateString(undefined, {month:"short", day:"numeric"})}</small>
      </button>)}
      {!found.length && <p className="dim">{query ? "No matching chats" : "Your conversations will appear here."}</p>}
    </nav>
  </aside>;
}
