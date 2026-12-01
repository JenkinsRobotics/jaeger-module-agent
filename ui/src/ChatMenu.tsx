/** What a person can do with one saved chat: rename it, pin it, put it in a group, delete it. */
import { useEffect, useState } from "react";
import type { ConversationSummary } from "./ConversationHistory";

export type ChatChange = { name?: string; pinned?: boolean; folder?: string };

export function ChatMenu({ chat, folders, at, onChange, onRename, onDelete, onClose }: {
  chat: ConversationSummary;
  folders: string[];
  /** Where the menu opens, in the window. */
  at: { x: number; y: number };
  onChange: (change: ChatChange) => void;
  onRename: () => void;
  onDelete: () => void;
  onClose: () => void;
}) {
  const [group, setGroup] = useState("");
  const [sure, setSure] = useState(false);
  useEffect(() => {
    const away = (e: PointerEvent) => { if (!(e.target as Element).closest?.(".chat-menu")) onClose(); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    document.addEventListener("pointerdown", away); document.addEventListener("keydown", key, true);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", key, true); };
  }, [onClose]);
  const act = (change: ChatChange) => { onChange(change); onClose(); };
  return <div className="chat-menu nx-pop" role="menu" aria-label={`Options for ${chat.title}`}
    style={{ left: Math.min(at.x, window.innerWidth - 232), top: Math.min(at.y, window.innerHeight - 300) }}>
    <button type="button" role="menuitem" className="nx-row" onClick={() => { onRename(); onClose(); }}>Rename</button>
    <button type="button" role="menuitem" className="nx-row" onClick={() => act({ pinned: !chat.pinned })}>{chat.pinned ? "Unpin" : "Pin"}</button>
    <span className="nx-sep" />
    <div className="nx-pop-head">Group</div>
    {folders.map(name => <button key={name} type="button" role="menuitemradio" aria-checked={chat.folder === name} className="nx-row" aria-pressed={chat.folder === name}
      onClick={() => act({ folder: name })}>{name}</button>)}
    {chat.folder ? <button type="button" role="menuitem" className="nx-row" onClick={() => act({ folder: "" })}>No group</button> : null}
    <form onSubmit={e => { e.preventDefault(); if (group.trim()) act({ folder: group }); }}>
      <input aria-label="New group" placeholder="New group…" value={group} maxLength={60} onChange={e => setGroup(e.target.value)} />
    </form>
    <span className="nx-sep" />
    <button type="button" role="menuitem" className="nx-row chat-delete" onClick={() => { if (sure) { onDelete(); onClose(); } else setSure(true); }}>
      {sure ? "Delete for good? Press again" : "Delete permanently"}</button>
  </div>;
}
