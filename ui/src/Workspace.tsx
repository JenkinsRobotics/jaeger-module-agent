/** The agent's workspace: the files it has made and the helpers working for it. A pane beside the conversation, and the Agent section's Workspace page. */
import { useEffect, useState } from "react";
import { api } from "./App";
import { Icon } from "./app-shell/AppShell";
import "./workspace.css";

type File = { path: string; size: number; modified: number };
type Task = { id: string; task: string; status: string; result: string };
type Open = { path: string; text: string; cut: boolean };

const size = (bytes: number) => bytes < 1024 ? `${bytes} B` : bytes < 1048576 ? `${(bytes / 1024).toFixed(1)} KB` : `${(bytes / 1048576).toFixed(1)} MB`;
const when = (seconds: number) => new Date(seconds * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

/** `tick` changes when the agent's state does, so the lists follow its work. */
export function Workspace({ tick }: { tick: string }) {
  const [files, setFiles] = useState<File[]>([]);
  const [folder, setFolder] = useState("");
  const [tasks, setTasks] = useState<Task[]>([]);
  const [find, setFind] = useState("");
  const [open, setOpen] = useState<Open | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    Promise.all([api<{ folder: string; files: File[] }>("/api/workspace"), api<Task[]>("/api/tasks")])
      .then(([space, work]) => { if (current) { setFiles(space.files); setFolder(space.folder); setTasks(work); setError(""); } })
      .catch(e => { if (current) setError((e as Error).message); });
    return () => { current = false; };
  }, [tick]);
  const show = (path: string) => api<Open>(`/api/workspace/file?path=${encodeURIComponent(path)}`).then(setOpen, e => setError((e as Error).message));
  if (open) return <div className="workspace">
    <header className="workspace-bar"><button type="button" aria-label="Back to the workspace" onClick={() => setOpen(null)}><Icon name="chevron-right" /></button><span>{open.path}</span></header>
    <pre className="workspace-text">{open.text}{open.cut ? "\n… the rest is not shown" : ""}</pre>
  </div>;
  const shown = files.filter(f => f.path.toLowerCase().includes(find.toLowerCase()));
  return <div className="workspace">
    <input type="search" aria-label="Search the workspace" placeholder="Search files" value={find} onChange={e => setFind(e.target.value)} />
    {error ? <p className="workspace-note" role="alert">{error}</p> : null}
    <h3>Helpers</h3>
    {tasks.length ? <ul>{tasks.slice(0, 8).map(t => <li key={t.id}><span title={t.result || t.task}>{t.task}</span><small>{t.status}</small></li>)}</ul>
      : <p className="workspace-note">No helpers have been given work.</p>}
    <h3>Files</h3>
    {shown.length ? <ul>{shown.map(f => <li key={f.path}><button type="button" onClick={() => show(f.path)}><Icon name="folder" /><span>{f.path}</span></button><small>{size(f.size)} · {when(f.modified)}</small></li>)}</ul>
      : <p className="workspace-note">{files.length ? "No file matches." : "The agent has not made any files yet."}</p>}
    {folder ? <p className="workspace-note" title={folder}>Folder: {folder}</p> : null}
  </div>;
}
