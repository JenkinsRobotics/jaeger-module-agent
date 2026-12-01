/** The composer's "+": what can be added to a message or to the agent. A file's text, a skill, the tools it may use, and its integrations. */
import { useEffect, useRef, useState } from "react";
import { api } from "./App";
import { Icon } from "./app-shell/AppShell";

type Integration = { name: string; enabled: boolean; connected?: boolean; error?: string };

const LARGEST = 100_000;      // characters of a file put into the message

export function ChatAdd({ onAttach, onTools, onPage, onClose }: {
  /** Text to put at the end of the message being written. */
  onAttach: (text: string) => void;
  onTools: () => void;
  onPage: (id: string) => void;
  onClose: () => void;
}) {
  const [integrations, setIntegrations] = useState<Integration[]>([]);
  const [error, setError] = useState("");
  const picker = useRef<HTMLInputElement>(null);
  useEffect(() => { api<Integration[]>("/api/integrations").then(setIntegrations, () => undefined); }, []);
  const attach = async (files: FileList | null) => {
    const added: string[] = [];
    for (const file of Array.from(files ?? [])) {
      const text = await file.text();
      if (text.includes("\0")) { setError(`${file.name} is not a text file. Only text can be added to a message.`); return; }
      added.push(`\n\nFile ${file.name}:\n\`\`\`\n${text.slice(0, LARGEST)}${text.length > LARGEST ? "\n… the rest is left out" : ""}\n\`\`\`\n`);
    }
    if (added.length) { onAttach(added.join("")); onClose(); }
  };
  const row = (icon: string, label: string, hint: string, onClick: () => void) =>
    <button type="button" className="chat-add-row" onClick={onClick}><Icon name={icon} /><b>{label}</b><span>{hint}</span></button>;
  const go = (id: string) => () => { onClose(); onPage(id); };
  return <div className="chat-add">
    <input ref={picker} type="file" multiple hidden aria-label="Text files to add" onChange={e => void attach(e.target.files)} />
    {row("folder", "Files", "Add a text file's contents to the message", () => picker.current?.click())}
    {row("wrench", "Tools", "Choose what the agent may use", onTools)}
    {row("sparkles", "Skill", "Write instructions the agent can follow", go("skills"))}
    {row("history", "Memory", "See and manage what the agent remembers", go("memory"))}
    <small>Integrations</small>
    {integrations.map(i => <button key={i.name} type="button" className="chat-add-row" onClick={go("integrations")}><Icon name="plug" /><b>{i.name}</b>
      <span>{!i.enabled ? "Off" : i.connected ? "Connected" : i.error || "Not connected"}</span></button>)}
    {row("plus", integrations.length ? "Add another" : "Connect an integration", "Tools from a server the agent can call", go("integrations"))}
    {error ? <p role="alert">{error}</p> : null}
  </div>;
}
