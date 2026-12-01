import {IdentityPicker} from "./Identity";
import {
  useCallback,
  useId,
  cloneElement,
  isValidElement,
  Children,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { AgentMenu } from "./AgentMenu";
import { Panes } from "./Panes";
import { SettingsPage } from "./SettingsPage";
import { VoiceButtons } from "./VoiceButtons";
import { ChatTabs } from "./ChatTabs";
import { Workspace } from "./Workspace";
import "./panes.css";
import { ContextMenu, ContextRing, contextUsed } from "./ContextMenu";
import { AppShell, Row, type ShellMenu, type ShellSection } from "./app-shell/AppShell";
import { Activity, type ActivityEvent } from "./Activity";
import { PAGES } from "./robot/pages/registry";
import "./robot/app.css";
import { Avatar, type AvatarSettings } from "./Avatar";
import { Icon } from "./app-shell/AppShell";
import { ChatControls, type ChatMenu } from "./ChatControls";
import { ReplyMarkdown } from "./ReplyMarkdown";
import { MessageActions } from "./MessageActions";
import { ConversationHistory, type ConversationSummary } from "./ConversationHistory";
import "./chat.css";

export type AgentSettings = {
  provider: string;
  model: string;
  model_path: string;
  base_url: string;
  api_key_env: string;
  system_prompt: string;
  ctx: number;
  max_tokens: number;
  temperature: number;
  max_iterations: number;
  max_tool_calls: number;
  turn_timeout_s: number;
  turn_token_budget: number;
  tools_enabled: boolean;
  context_protection: boolean;
  persist_sessions: boolean;
  helpers_enabled: boolean;
  helper_workers: number;
  helper_timeout_s: number;
  disabled_tools: string[];
};
type Connection = {
  name: string;
  url: string;
  token_env: string;
  enabled: boolean;
  allowed_tools: string[];
  timeout_s: number;
  connected?: boolean;
  error?: string;
};
export type Settings = {
  robot_name: string;
  robot_profile: string;
  agent: AgentSettings;
  voice: {
    enabled: boolean;
    speak_replies: boolean;
    microphone_enabled: boolean;
    voice: string;
    hearing: string;
    input_device: string | number | null;
    output_device: string | number | null;
  };
  avatar: AvatarSettings;
  appearance: {
    app_icon: string;
    menu_icon: string;
    menu_style: "classic" | "control_center";
  };
  integrations: Connection[];
};
export type State = {
  session?: string;
  ready: boolean;
  status: string;
  error?: string;
  model: string;
  provider: string;
  queued: number;
  voice: boolean;
  robot_name: string;
  usage?: {
    prompt_tokens?: number;
    completion_tokens?: number;
    model_rounds?: number;
  };
};
type Turn = {
  id: number;
  user: string;
  answer: string;
  outcome: string;
  error?: string;
};
type Conversation = {state: State; history: Turn[]; activity: ActivityEvent[]; conversations: ConversationSummary[]};
export type Tool = {
  name: string;
  description: string;
  category: string;
  permission: string;
  side_effect: string;
  available: boolean;
  enabled: boolean;
};
type Skill = {
  name: string;
  description: string;
  category: string;
  origin: string;
  path: string;
};
type Task = {
  id: string;
  parent: string;
  task: string;
  status: string;
  result: string;
};
type Device = {
  hostname: string;
  platform: string;
  machine: string;
  cpu_percent?: number;
  ram_percent?: number;
  ram_total_gb?: number;
  disk_free_gb: number;
  state_dir: string;
  modules: { name: string; installed: boolean; version: string | null }[];
  capabilities: { name: string; status: string }[];
  audio_devices: {
    id: number;
    name: string;
    inputs: number;
    outputs: number;
  }[];
};
export type Model = { id: string; path?: string; source: string };
type CatalogTool = { name: string; description: string; schema: unknown };

export async function api<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(
    path,
    body === undefined
      ? undefined
      : {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Jaeger-Request": "1",
          },
          body: JSON.stringify(body),
        },
  );
  const value = await response.json();
  if (!response.ok)
    throw new Error(value.error || `Request failed (${response.status})`);
  return value as T;
}
const MARK = (
  <svg viewBox="0 0 64 64" aria-hidden="true">
    <rect width="64" height="64" rx="18" fill="currentColor" opacity=".12" />
    <rect x="14" y="20" width="13" height="24" rx="6" fill="currentColor" />
    <rect x="37" y="20" width="13" height="24" rx="6" fill="currentColor" />
  </svg>
);
const TITLES: Record<string, string> = {
  ...Object.fromEntries(PAGES.map(p => [p.id, p.label])),
  chat: "Conversation",
  tasks: "Tasks & helpers",
  device: "This robot",
  models: "Models",
  memory: "Memory",
  tools: "Tools",
  skills: "Skills",
  integrations: "Integrations",
  workspace: "Workspace",
  voice: "Voice",
  appearance: "App icon",
  menubar: "Menu bar",
  settings: "Identity",
  instructions: "Instructions",
  helpers: "Helpers",
};
const HINTS: Record<string, string> = {
  instructions: "What the agent is told at the start of every conversation.",
  helpers: "Temporary helpers the agent may hand read-only work to.",
  menubar: "The icon in the macOS menu bar and what it opens.",
  chat: "One primary agent. Your robot, its tools, and your conversation.",
  tasks: "Follow real work and the temporary helpers assigned by your agent.",
  device:
    "Live host health, installed modules, and connected robot capabilities.",
  models: "Choose where the robot thinks and how much work each turn can do.",
  memory: "Inspect and manage the facts your agent remembers.",
  tools: "Choose the capabilities available to the primary agent.",
  skills: "Browse installed instructions or add your own Markdown skill.",
  integrations:
    "Connect MCP services and explicitly choose the tools your agent may use.",
  voice: "Configure the robot’s speech and hearing.",
  appearance: "The icon in the Dock and in the app.",
  settings: "The robot’s name and the kind of robot it is.",
};
function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="card">
      <h2>{title}</h2>
      {children}
    </section>
  );
}
function Field({
  label,
  children,
  hint,
}: {
  label: string;
  children: ReactNode;
  hint?: string;
}) {
  const id = useId();
  const controls = (nodes: ReactNode): ReactNode =>
    Children.map(nodes, (child) => {
      if (!isValidElement<{ children?: ReactNode }>(child)) return child;
      if (["input", "select", "textarea"].includes(String(child.type)))
        return cloneElement(child, {
          id,
          "aria-label": label,
          "aria-describedby": hint ? `${id}-hint` : undefined,
        } as never);
      return child.props.children
        ? cloneElement(child, {}, controls(child.props.children))
        : child;
    });
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {controls(children)}
      {hint && <small id={`${id}-hint`}>{hint}</small>}
    </div>
  );
}
function Toggle({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (b: boolean) => void;
}) {
  return (
    <label className="toggle">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span>{label}</span>
    </label>
  );
}
function Badge({
  children,
  tone = "",
}: {
  children: ReactNode;
  tone?: string;
}) {
  return <span className={`badge ${tone}`}>{children}</span>;
}

/** The robot pages that are about the avatar: they sit in the Avatar category; the rest are the robot's. */
const AVATAR_PAGES = ["avatars", "outputs", "assets", "editors", "perform"];

export function App({ compact = false }: { compact?: boolean }) {
  const [page, setPage] = useState(() =>
    !compact && location.hash.slice(1) in TITLES ? location.hash.slice(1) : "chat",
  );
  useEffect(() => {
    if (compact) return;
    const change = () =>
      setPage(
        location.hash.slice(1) in TITLES ? location.hash.slice(1) : "chat",
      );
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  const [state, setState] = useState<State>({
    ready: false,
    status: "connecting",
    model: "",
    provider: "",
    queued: 0,
    voice: false,
    robot_name: "Jaeger",
  });
  const [settings, setSettings] = useState<Settings | null>(null);
  const [history, setHistory] = useState<Turn[]>([]);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [changingChat, setChangingChat] = useState(false);
  const sessionRef = useRef("");
  const drafts = useRef(new Map<string, string>());
  const draftRef = useRef("");
  const readSequence = useRef(0);
  const [pending, setPending] = useState<{
    id: string;
    user: string;
    answer: string;
  } | null>(null);
  const [feed, setFeed] = useState<ActivityEvent[]>([]);
  const [avatarVisible, setAvatarVisible] = useState(
    () => !compact && localStorage.getItem("agent-avatar-visible") !== "0",
  );
  const [draft, updateDraft] = useState("");
  const setDraft = (value: string) => {draftRef.current = value; updateDraft(value);};
  const [chatMenu, setChatMenu] = useState<ChatMenu>("");
  const [editing, setEditing] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [tools, setTools] = useState<Tool[]>([]);
  const [skills, setSkills] = useState<Skill[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [facts, setFacts] = useState<Record<string, string>>({});
  const [device, setDevice] = useState<Device | null>(null);
  const [models, setModels] = useState<Model[]>([]);
  const [connections, setConnections] = useState<Connection[]>([]);
  const [catalogs, setCatalogs] = useState<Record<string, CatalogTool[]>>({});
  const [filter, setFilter] = useState("");
  const [factKey, setFactKey] = useState("");
  const [factValue, setFactValue] = useState("");
  const [skillName, setSkillName] = useState("");
  const [skillText, setSkillText] = useState("");
  const [connectionName, setConnectionName] = useState("");
  const [connectionUrl, setConnectionUrl] = useState("");
  const [secret, setSecret] = useState("");
  const bottom = useRef<HTMLDivElement>(null);
  const act = async (fn: () => Promise<unknown>, message = "") => {
    setError("");
    setNotice("");
    try {
      await fn();
      if (message) setNotice(message);
    } catch (e) {
      setError(String((e as Error).message));
    }
  };
  const refresh = useCallback(async () => {
    const sequence = ++readSequence.current;
    const value = await api<Conversation>("/api/conversation");
    if (sequence !== readSequence.current) return;
    const session = value.state.session || "robot";
    if (session !== sessionRef.current) {
      if (sessionRef.current) drafts.current.set(sessionRef.current, draftRef.current);
      sessionRef.current = session;
      setDraft(drafts.current.get(session) || "");
      setPending(null); setEditing(false); setChatMenu(""); setError(""); setNotice("");
    }
    setState(value.state); setHistory(value.history);
    setFeed(value.activity); setConversations(value.conversations);
  }, []);
  useEffect(() => {
    let active = true;
    let retry: ReturnType<typeof setTimeout>;
    const load = () => Promise.all([
      api<Settings>("/api/settings"), refresh(),
    ]).then(([settings]) => {
      if (active) setSettings(settings);
    }).catch(() => {
      if (active) {setState(s=>({...s,status:"offline",ready:false}));retry=setTimeout(load,2500);}
    });
    void load();
    const timer = window.setInterval(
      () =>
        api<State>("/api/state")
          .then(s => s.session !== sessionRef.current ? refresh() : setState(s))
          .catch(() =>
            setState((s) => ({ ...s, status: "offline", ready: false })),
          ),
      2500,
    );
    const es = new EventSource("/events");
    es.onmessage = (message) => {
      const e = JSON.parse(message.data);
      if (e.event === "resync" || e.event === "conversation") {
        void load();
        return;
      }
      if (e.session && e.session !== sessionRef.current) {void refresh(); return;}
      if (e.event === "user")
        setPending({ id: e.data?.request_id || "", user: e.text, answer: "" });
      if (e.event === "delta")
        setPending((p) => (p ? { ...p, answer: p.answer + e.text } : p));
      if (e.event === "assistant")
        setPending((p) => (p ? { ...p, answer: e.text } : p));
      if (e.event === "error") setError(e.text);
      if (e.event === "settings" || e.event === "appearance") void api<Settings>("/api/settings").then(setSettings).catch(()=>{});
      if (e.event === "done") {
        void refresh()
          .then(() =>
            setPending((p) =>
              !e.data?.request_id || p?.id === e.data.request_id ? null : p,
            ),
          )
          .catch((err) => setError(err.message));
      }
      if (
        e.request_id &&
        [
          "user",
          "assistant",
          "thinking",
          "model_step",
          "tool",
          "helper",
          "error",
          "done",
        ].includes(e.event)
      )
        setFeed((f) => [...f, e].slice(-500));
    };
    return () => {
      active = false;
      clearTimeout(retry);
      window.clearInterval(timer);
      es.close();
    };
  }, [refresh]);
  useEffect(() => {
    bottom.current?.scrollIntoView?.({ block: "end" });
  }, [history, pending]);
  useEffect(() => {
    let current = true;
    const load = async () => {
      if (page === "tools") {
        const v = await api<Tool[]>("/api/tools");
        if (current) setTools(v);
      }
      if (page === "skills") {
        const v = await api<Skill[]>("/api/skills");
        if (current) setSkills(v);
      }
      if (page === "memory") {
        const v = await api<Record<string, string>>("/api/memory");
        if (current) setFacts(v);
      }
      if (page === "tasks") {
        const v = await api<Task[]>("/api/tasks");
        if (current) setTasks(v);
      }
      if (page === "device" || page === "voice") {
        const v = await api<Device>("/api/device");
        if (current) setDevice(v);
      }
      if (page === "models") {
        const v = await api<Model[]>("/api/models");
        if (current) setModels(v);
      }
      if (page === "integrations") {
        const v = await api<Connection[]>("/api/integrations");
        if (current) setConnections(v);
      }
    };
    setFilter("");
    void load().catch((e) => setError(e.message));
    const timer = window.setInterval(
      () => void load().catch(() => {}),
      page === "device" || page === "tasks" ? 3000 : 30000,
    );
    return () => {
      current = false;
      window.clearInterval(timer);
    };
  }, [page]);
  const agent = (patch: Partial<AgentSettings>) =>
    setSettings((s) => (s ? { ...s, agent: { ...s.agent, ...patch } } : s));
  const voice = (patch: Partial<Settings["voice"]>) =>
    setSettings((s) => (s ? { ...s, voice: { ...s.voice, ...patch } } : s));
  const save = () =>
    act(async () => {
      setSaving(true);
      try {
        await api("/api/settings", settings);
        await refresh();
      } finally {
        setSaving(false);
      }
    }, "Settings saved. The agent is starting with this configuration.");
  const saveButton = (
    <button
      className="primary"
      disabled={
        !settings || saving || state.queued > 0 || state.status === "starting"
      }
      onClick={save}
    >
      {saving ? "Applying…" : "Save & apply"}
    </button>
  );
  const search = (
    <input
      className="search"
      aria-label="Filter items"
      type="search"
      placeholder="Search…"
      value={filter}
      onChange={(e) => setFilter(e.target.value)}
    />
  );
  const matches = (value: string) =>
    value.toLowerCase().includes(filter.toLowerCase());
  const send = () =>
    act(async () => {
      if (!draft.trim() || !["ready", "working"].includes(state.status)) return;
      await api("/api/chat", { text: draft, session: state.session });
      setDraft("");
      setEditing(false);
      await refresh();
    });
  const chatBusy = changingChat || state.queued > 0 || ["working", "starting", "switching", "connecting", "offline"].includes(state.status);
  const changeChat = (session?: string) => act(async () => {
    setChangingChat(true);
    try {
      await api(session ? "/api/conversation/select" : "/api/topic", session ? {session} : {});
      await refresh();
    } finally {setChangingChat(false);}
  });
  const chatTitle = conversations.find(c => c.id === state.session)?.title || "New chat";
  const toggleAvatar = () => { setAvatarVisible(!avatarVisible); localStorage.setItem("agent-avatar-visible", avatarVisible ? "0" : "1"); };
  // The header's right-panel toggle: the activity panel beside the conversation.
  const [activityVisible, setActivityVisible] = useState(() => localStorage.getItem("agent-activity-visible") !== "0");
  const [trayOpen, setTrayOpen] = useState(() => localStorage.getItem("agent-tray-open") === "1");
  const toggleTray = () => { setTrayOpen(!trayOpen); localStorage.setItem("agent-tray-open", trayOpen ? "0" : "1"); };
  const [workspaceVisible, setWorkspaceVisible] = useState(() => localStorage.getItem("agent-workspace-visible") === "1");
  const toggleWorkspace = () => { setWorkspaceVisible(!workspaceVisible); localStorage.setItem("agent-workspace-visible", workspaceVisible ? "0" : "1"); };
  const toggleActivity = () => { setActivityVisible(!activityVisible); localStorage.setItem("agent-activity-visible", activityVisible ? "0" : "1"); };
  const openMain = (page: string) => {
    const bridge = (window as unknown as {pywebview?: {api?: {open_page: (page: string) => Promise<void>}}}).pywebview?.api;
    if (bridge) void bridge.open_page(page).catch(e => setError(String(e)));
    else window.open(`/#${page}`, "jaeger-agent");
  };
  // The chats open as tabs. The open chat is always one of them; a deleted chat's tab goes with it.
  const [tabs, setTabs] = useState<string[]>(() => { try { return JSON.parse(localStorage.getItem("agent-chat-tabs") || "[]"); } catch { return []; } });
  useEffect(() => {
    if (!conversations.length) return;
    const known = new Set(conversations.map(c => c.id));
    const next = tabs.filter(id => known.has(id));
    if (state.session && known.has(state.session) && !next.includes(state.session)) next.push(state.session);
    if (next.length !== tabs.length || next.some((id, i) => id !== tabs[i])) { setTabs(next); localStorage.setItem("agent-chat-tabs", JSON.stringify(next)); }
  }, [conversations, state.session, tabs]);
  const closeTab = (id: string) => {
    const next = tabs.filter(tab => tab !== id);
    setTabs(next); localStorage.setItem("agent-chat-tabs", JSON.stringify(next));
    if (id === state.session && next.length) void changeChat(next[Math.max(0, tabs.indexOf(id) - 1)]);
  };
  let content: ReactNode = null;
  if (page === "chat")
    content = (() => {
      const chat = (<>
        {compact ? null : <ChatTabs open={tabs} conversations={conversations} selected={state.session} busy={chatBusy}
          onSelect={id => { if (id !== state.session) void changeChat(id); }} onClose={closeTab} onNew={() => void changeChat()} />}
        <section className="card conversation">
          <div className="conversation-actions">
            {state.status === "stopped" && <button onClick={() => act(() => api("/api/start", {}))}>Start agent</button>}
          </div>
          <div className="messages" role="log" aria-label="Conversation">
            {!history.length && !pending && (
              <div className="empty">
                <div className="hero-mark">{MARK}</div>
                <h2>What can I help with?</h2>
                <p>Your robot, ready when you are.</p>
              </div>
            )}
            {history.map((t) => (
              <div key={t.id} className="exchange">
                <div className="msg user">{t.user}</div>
                <div className="user-actions"><MessageActions text={t.user} onEdit={() => { setDraft(t.user); setEditing(true); document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus(); }} /></div>
                <div className="msg assistant">
                  <ReplyMarkdown text={t.answer || t.error || "Turn ended without a spoken reply."} streaming={false} />
                  {t.outcome !== "completed" && <small>{t.outcome}</small>}
                  <MessageActions text={t.answer || t.error || ""} onRead={state.voice && t.answer ? () => api("/api/read", {text:t.answer}) : undefined} />
                </div>
              </div>
            ))}
            {pending && (
              <div className="exchange">
                <div className="msg user">{pending.user}</div>
                <div className="msg assistant">
                  <ReplyMarkdown text={pending.answer || "Thinking…"} streaming />
                </div>
              </div>
            )}
            <div ref={bottom} />
          </div>
          <form
            className="composer"
            onSubmit={(e) => {
              e.preventDefault();
              void send();
            }}
          >
            {editing && <div className="chat-edit-note">Editing a previous message · sends as a new turn<button type="button" onClick={() => {setEditing(false);setDraft("");}}>Cancel</button></div>}
            <textarea
              rows={2}
              aria-label="Message the agent"
              placeholder={`Message ${state.robot_name || "Jaeger"}…`}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  void send();
                }
              }}
            />
            <div className="composer-footer">
              {settings && <ChatControls settings={settings} state={state} menu={chatMenu} onMenu={setChatMenu}
                onSaved={(next, current) => {setSettings(next);setState(current);}}
                onAttach={text => setDraft(draft + text)} onPage={id => { if (compact) openMain(id); else { location.hash = id; setPage(id); } }} />}
              {state.status === "working" && (
                <button
                  type="button"
                  className="composer-icon"
                  aria-label="Stop agent"
                  title="Stop agent"
                  onClick={() => act(() => api("/api/stop", {}))}
                >
                  ■
                </button>
              )}
              {settings && <VoiceButtons settings={settings} busy={chatBusy} onError={setError}
                onText={text => setDraft(draftRef.current ? `${draftRef.current.trimEnd()} ${text}` : text)}
                onSaved={(next, current) => { setSettings(next); setState(current); }} />}
              {draft.trim() ? <button className="composer-send" aria-label="Send message" disabled={!["ready", "working"].includes(state.status)}>↑</button> : null}
            </div>
          </form>
        </section>
      </>);
      // The page's views, side by side. The conversation is always there; the others are opened from the header's +.
      return <Panes id={compact ? "chat-window" : "chat"} panes={[
        { id: "chat", title: "Conversation", content: chat },
        ...(avatarVisible && settings ? [{ id: "avatar", title: "Avatar", content:
          <Avatar settings={settings.avatar} onSettings={(avatar) => setSettings({ ...settings, avatar })} onClose={toggleAvatar} /> }] : []),
        ...(!compact && workspaceVisible ? [{ id: "workspace", title: "Workspace", content: <Workspace tick={`${state.status}${state.queued}`} /> }] : []),
        ...(!compact && activityVisible ? [{ id: "activity", title: "Activity", content: <Activity events={feed} /> }] : []),
      ]} />;
    })();
  if (page === "workspace") content = <Panes id="workspace" panes={[{ id: "workspace", title: "Workspace", content: <Workspace tick={`${state.status}${state.queued}`} /> }]} />;
  if (page === "models" && settings) {
    const a = settings.agent;
    content = (
      <SettingsPage title={TITLES.models} hint={HINTS.models}>
        <div className="page-actions">
          {saveButton}
          <button
            onClick={() =>
              act(async () => {
                setModels(await api<Model[]>("/api/models/discover", {}));
              }, "Provider models refreshed.")
            }
          >
            Discover provider models
          </button>
        </div>
        <div className="cards-grid">
          <Card title="Primary model">
            <div className="form-grid">
              <Field label="Provider">
                <select
                  value={a.provider}
                  onChange={(e) => agent({ provider: e.target.value })}
                >
                  {[
                    "llama_cpp",
                    "mlx",
                    "openai",
                    "ollama",
                    "lmstudio",
                    "anthropic",
                    "gemini",
                  ].map((p) => (
                    <option key={p}>{p}</option>
                  ))}
                </select>
              </Field>
              <Field label="Model ID">
                <input
                  value={a.model}
                  onChange={(e) => agent({ model: e.target.value })}
                />
              </Field>
              <Field
                label="Local model path"
                hint="GGUF for llama.cpp; model directory for MLX."
              >
                <input
                  value={a.model_path}
                  onChange={(e) => agent({ model_path: e.target.value })}
                />
              </Field>
              <Field label="Provider endpoint">
                <input
                  placeholder="http://127.0.0.1:11434/v1"
                  value={a.base_url}
                  onChange={(e) => agent({ base_url: e.target.value })}
                />
              </Field>
              <Field label="API key environment variable">
                <input
                  placeholder="OPENAI_API_KEY"
                  value={a.api_key_env}
                  onChange={(e) => agent({ api_key_env: e.target.value })}
                />
              </Field>
              <Field
                label="Store API key"
                hint="Stored locally; never returned by the settings API."
              >
                <div className="inline">
                  <input
                    type="password"
                    autoComplete="new-password"
                    value={secret}
                    onChange={(e) => setSecret(e.target.value)}
                  />
                  <button
                    disabled={!a.api_key_env || !secret}
                    onClick={() =>
                      act(async () => {
                        await api("/api/credentials", {
                          name: a.api_key_env,
                          value: secret,
                        });
                        setSecret("");
                      }, "Credential saved.")
                    }
                  >
                    Store
                  </button>
                </div>
              </Field>
            </div>
          </Card>
          <Card title="Turn limits">
            <div className="form-grid">
              {(
                [
                  "ctx",
                  "max_tokens",
                  "max_iterations",
                  "max_tool_calls",
                  "turn_timeout_s",
                  "turn_token_budget",
                ] as const
              ).map((k) => (
                <Field
                  key={k}
                  label={
                    {
                      ctx: "Context tokens",
                      max_tokens: "Reply tokens",
                      max_iterations: "Model rounds",
                      max_tool_calls: "Tool calls",
                      turn_timeout_s: "Turn timeout (seconds)",
                      turn_token_budget: "Total token cap (0 = off)",
                    }[k]
                  }
                >
                  <input
                    type="number"
                    min={k === "turn_token_budget" ? 0 : 1}
                    value={a[k]}
                    onChange={(e) => agent({ [k]: Number(e.target.value) })}
                  />
                </Field>
              ))}
            </div>
            <Toggle
              label="Protect the model’s context window"
              checked={a.context_protection}
              onChange={(b) => agent({ context_protection: b })}
            />
          </Card>
        </div>
        <Card title="Available models">
          {models.length ? (
            models.map((m) => (
              <div className="list-row" key={m.source + m.id}>
                <div>
                  <strong>{m.id}</strong>
                  <small>{m.path || m.source}</small>
                </div>
                <button
                  onClick={() =>
                    agent(
                      m.path
                        ? {
                            provider: "llama_cpp",
                            model: m.id,
                            model_path: m.path,
                          }
                        : { model: m.id },
                    )
                  }
                >
                  Select
                </button>
              </div>
            ))
          ) : (
            <p className="dim">
              Enter a model ID or local path, or save a provider endpoint and
              discover its models.
            </p>
          )}
        </Card>
      </SettingsPage>
    );
  }
  if (page === "device")
    content = device ? (
      <>
        <div className="stats">
          <Card title="Processor">
            <strong className="metric">
              {device.cpu_percent === undefined
                ? "Unavailable"
                : `${device.cpu_percent}%`}
            </strong>
            <small>{device.machine}</small>
          </Card>
          <Card title="Memory">
            <strong className="metric">
              {device.ram_percent === undefined
                ? "Unavailable"
                : `${device.ram_percent}%`}
            </strong>
            <small>
              {device.ram_total_gb ? `${device.ram_total_gb} GB total` : ""}
            </small>
          </Card>
          <Card title="Storage">
            <strong className="metric">{device.disk_free_gb} GB</strong>
            <small>Free on the state volume</small>
          </Card>
        </div>
        <div className="cards-grid">
          <Card title="Robot connection">
            <h3>{state.robot_name}</h3>
            <p>{device.hostname}</p>
            <p className="dim">{device.platform}</p>
            <div className="page-actions">
              <button onClick={() => act(() => api("/api/start", {}))}>
                Start / restart agent
              </button>
              <button
                className="danger"
                onClick={() => act(() => api("/api/stop", {}))}
              >
                Stop agent work
              </button>
            </div>
            <p className="dim">
              Agent Stop cancels software work. Physical emergency stops remain
              on the robot.
            </p>
            {device.capabilities.length ? (
              device.capabilities.map((c) => (
                <div className="list-row" key={c.name}>
                  {c.name}
                  <Badge>{c.status}</Badge>
                </div>
              ))
            ) : (
              <p className="dim">
                No hardware capabilities reported by a connected robot.
              </p>
            )}
          </Card>
          <Card title="Installed modules">
            {device.modules.map((m) => (
              <div className="list-row" key={m.name}>
                <strong>{m.name}</strong>
                <Badge tone={m.installed ? "ok" : ""}>
                  {m.version || "Not installed"}
                </Badge>
              </div>
            ))}
            <p className="dim">
              Installed modules are listed separately from connected hardware.
            </p>
          </Card>
        </div>
      </>
    ) : (
      <p className="dim">Reading device health…</p>
    );
  if (page === "tasks")
    content = (
      <>
        <div className="page-actions">
          <button
            className="danger"
            onClick={() => act(() => api("/api/stop", {}))}
          >
            Stop all agent work
          </button>
          {search}
        </div>
        <Card title="Task history">
          {!tasks.length && (
            <p className="dim">
              No tasks yet. Helpers are created only when the primary agent
              delegates work.
            </p>
          )}
          {tasks
            .filter((t) => matches(t.task))
            .map((t) => (
              <div className="task" key={t.id}>
                <div className="list-row">
                  <div>
                    <Badge>
                      {t.parent === "operator" ? "Primary agent" : "Helper"}
                    </Badge>
                    <strong>{t.task}</strong>
                  </div>
                  <Badge tone={t.status === "completed" ? "ok" : ""}>
                    {t.status}
                  </Badge>
                  {["running", "queued"].includes(t.status) && (
                    <button
                      onClick={() =>
                        act(() => api("/api/tasks/cancel", { id: t.id }))
                      }
                    >
                      Cancel
                    </button>
                  )}
                </div>
                {t.result && (
                  <details>
                    <summary>Result</summary>
                    <pre>{t.result}</pre>
                  </details>
                )}
              </div>
            ))}
        </Card>
      </>
    );
  if (page === "memory")
    content = (
      <>
        <Card title="Remember a fact">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void act(async () => {
                await api("/api/memory", { key: factKey, value: factValue });
                setFacts(await api("/api/memory"));
                setFactKey("");
                setFactValue("");
              }, "Fact saved.");
            }}
          >
            <div className="form-grid">
              <Field label="Key">
                <input
                  required
                  value={factKey}
                  onChange={(e) => setFactKey(e.target.value)}
                />
              </Field>
              <Field label="Value">
                <input
                  required
                  value={factValue}
                  onChange={(e) => setFactValue(e.target.value)}
                />
              </Field>
            </div>
            <button className="primary" disabled={!factKey || !factValue}>
              Save fact
            </button>
          </form>
        </Card>
        <Card title="Saved facts">
          {search}
          {Object.entries(facts)
            .filter(([k, v]) => matches(k + " " + v))
            .map(([k, v]) => (
              <div className="list-row" key={k}>
                <div>
                  <strong>{k}</strong>
                  <span>{v}</span>
                </div>
                <button
                  onClick={() => {
                    setFactKey(k);
                    setFactValue(v);
                  }}
                >
                  Edit
                </button>
                <button
                  onClick={() =>
                    act(async () => {
                      await api("/api/memory", { key: k, delete: true });
                      setFacts(await api("/api/memory"));
                    }, "Fact forgotten.")
                  }
                >
                  Forget
                </button>
              </div>
            ))}
          {!Object.keys(facts).length && <p className="dim">No saved facts.</p>}
        </Card>
      </>
    );
  if (page === "tools" && settings)
    content = (
      <>
        <div className="page-actions">
          {search}
          {saveButton}
          <Toggle
            label="Agentic tools enabled"
            checked={settings.agent.tools_enabled}
            onChange={(b) => agent({ tools_enabled: b })}
          />
        </div>
        <Card title="Tool registry">
          {tools
            .filter((t) => matches(t.name + " " + t.description))
            .map((t) => (
              <div className="list-row" key={t.name}>
                <div>
                  <strong>{t.name}</strong>
                  <span>{t.description}</span>
                  <small>
                    {t.category} · {t.side_effect}
                    {t.permission ? ` · ${t.permission}` : ""}
                  </small>
                </div>
                <Badge tone={t.available ? "ok" : ""}>
                  {t.available ? "Available" : "Unavailable"}
                </Badge>
                <Toggle
                  label={`Enable ${t.name}`}
                  checked={!settings.agent.disabled_tools.includes(t.name)}
                  onChange={(b) =>
                    agent({
                      disabled_tools: b
                        ? settings.agent.disabled_tools.filter(
                            (n) => n !== t.name,
                          )
                        : [...settings.agent.disabled_tools, t.name],
                    })
                  }
                />
              </div>
            ))}
        </Card>
      </>
    );
  if (page === "skills")
    content = (
      <>
        <Card title="Add or update a personal skill">
          <div className="form-grid">
            <Field label="Skill name">
              <input
                placeholder="robot-inspection"
                value={skillName}
                onChange={(e) => setSkillName(e.target.value)}
              />
            </Field>
            <Field label="Instructions (Markdown)">
              <textarea
                rows={5}
                value={skillText}
                onChange={(e) => setSkillText(e.target.value)}
              />
            </Field>
          </div>
          <button
            className="primary"
            disabled={!skillName || !skillText}
            onClick={() =>
              act(async () => {
                await api("/api/skills", {
                  name: skillName,
                  content: skillText,
                });
                setSkills(await api("/api/skills"));
              }, "Skill saved. Its instructions are discoverable by the agent.")
            }
          >
            Save skill
          </button>
          <p className="dim">
            Instructions use the agent’s existing permissions. Saving a skill
            does not grant access to tools or devices.
          </p>
        </Card>
        <Card title="Installed skills">
          {search}
          {skills
            .filter((s) => matches(s.name + " " + s.description))
            .map((s) => (
              <div className="list-row" key={s.path}>
                <div>
                  <strong>{s.name}</strong>
                  <span>{s.description}</span>
                  <small>{s.category}</small>
                </div>
                <Badge>{s.origin}</Badge>
              </div>
            ))}
        </Card>
      </>
    );
  if (page === "integrations" && settings)
    content = (
      <>
        <div className="page-actions">{saveButton}</div>
        <Card title="Add MCP service">
          <div className="form-grid">
            <Field label="Connection name">
              <input
                value={connectionName}
                onChange={(e) => setConnectionName(e.target.value)}
              />
            </Field>
            <Field label="Streamable HTTP endpoint">
              <input
                placeholder="http://127.0.0.1:8780/mcp"
                value={connectionUrl}
                onChange={(e) => setConnectionUrl(e.target.value)}
              />
            </Field>
          </div>
          <button
            disabled={!connectionName || !connectionUrl}
            onClick={() => {
              setSettings({
                ...settings,
                integrations: [
                  ...settings.integrations,
                  {
                    name: connectionName,
                    url: connectionUrl,
                    token_env: "",
                    enabled: false,
                    allowed_tools: [],
                    timeout_s: 20,
                  },
                ],
              });
              setConnectionName("");
              setConnectionUrl("");
            }}
          >
            Add connection
          </button>
        </Card>
        {settings.integrations.map((c, index) => {
          const change = (patch: Partial<Connection>) =>
            setSettings({
              ...settings,
              integrations: settings.integrations.map((s, i) =>
                i === index ? { ...s, ...patch } : s,
              ),
            });
          const health = connections.find((s) => s.name === c.name);
          return (
            <Card key={c.name + index} title={c.name}>
              <div className="list-row">
                <span>{c.url}</span>
                <Badge tone={health?.connected ? "ok" : ""}>
                  {health?.connected ? "Connection tested" : "Not connected"}
                </Badge>
                <button
                  onClick={() =>
                    act(async () => {
                      const r = await api<{
                        ok: boolean;
                        tools: CatalogTool[];
                        error?: string;
                      }>("/api/integrations/test", { name: c.name });
                      if (!r.ok) throw new Error(r.error);
                      setCatalogs((v) => ({ ...v, [c.name]: r.tools }));
                      setConnections(await api("/api/integrations"));
                    }, "Connection tested. Select permitted tools, then save.")
                  }
                >
                  Test & discover
                </button>
                <button
                  onClick={() =>
                    setSettings({
                      ...settings,
                      integrations: settings.integrations.filter(
                        (_, i) => i !== index,
                      ),
                    })
                  }
                >
                  Remove
                </button>
              </div>
              <Field label="Token environment variable">
                <input
                  value={c.token_env}
                  onChange={(e) => change({ token_env: e.target.value })}
                />
              </Field>
              <Toggle
                label="Enable this connection"
                checked={c.enabled}
                onChange={(b) => change({ enabled: b })}
              />
              <Field label="Granted tool names (comma-separated)">
                <input
                  value={c.allowed_tools.join(", ")}
                  onChange={(e) =>
                    change({
                      allowed_tools: e.target.value
                        .split(",")
                        .map((t) => t.trim())
                        .filter(Boolean),
                    })
                  }
                />
              </Field>
              {catalogs[c.name]?.map((t) => (
                <div className="list-row" key={t.name}>
                  <div>
                    <strong>{t.name}</strong>
                    <span>{t.description}</span>
                  </div>
                  <Toggle
                    label={`Grant ${t.name}`}
                    checked={c.allowed_tools.includes(t.name)}
                    onChange={(b) =>
                      change({
                        allowed_tools: b
                          ? [...c.allowed_tools, t.name]
                          : c.allowed_tools.filter((n) => n !== t.name),
                      })
                    }
                  />
                </div>
              ))}
              {health?.error && <p className="error">{health.error}</p>}
            </Card>
          );
        })}
      </>
    );
  if (page === "voice" && settings)
    content = (
      <SettingsPage title={TITLES.voice} hint={HINTS.voice}>
        <div className="page-actions">{saveButton}</div>
        <Card title="Speech on this robot">
          <Toggle
            label="Enable the existing speech and hearing pipeline"
            checked={settings.voice.enabled}
            onChange={(b) => voice({ enabled: b })}
          />
          <Toggle
            label="Listen on the selected microphone"
            checked={settings.voice.microphone_enabled}
            onChange={(b) => voice({ microphone_enabled: b })}
          />
          <div className="form-grid">
            <Field label="Kokoro voice">
              <input
                value={settings.voice.voice}
                onChange={(e) => voice({ voice: e.target.value })}
              />
            </Field>
            <Field label="Whisper model">
              <input
                value={settings.voice.hearing}
                onChange={(e) => voice({ hearing: e.target.value })}
              />
            </Field>
            <Field label="Speaker">
              <select
                value={settings.voice.output_device ?? ""}
                onChange={(e) =>
                  voice({
                    output_device:
                      e.target.value === "" ? null : Number(e.target.value),
                  })
                }
              >
                <option value="">System default</option>
                {device?.audio_devices
                  .filter((d) => d.outputs > 0)
                  .map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name}
                    </option>
                  ))}
              </select>
            </Field>
            <Field label="Microphone">
              <select
                value={settings.voice.input_device ?? ""}
                onChange={(e) =>
                  voice({
                    input_device:
                      e.target.value === "" ? null : Number(e.target.value),
                  })
                }
              >
                <option value="">System default</option>
                {device?.audio_devices
                  .filter((d) => d.inputs > 0)
                  .map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name}
                    </option>
                  ))}
              </select>
            </Field>
          </div>
          <p className="dim">
            Voice replies play on the robot’s speaker. Audio modules and their
            models must be installed on that device.
          </p>
        </Card>
      </SettingsPage>
    );
  if (page === "settings" && settings)
    content = (
      <SettingsPage title="Identity" hint={HINTS.settings}>
        <div className="page-actions">{saveButton}</div>
        <Card title="This robot">
            <Field label="Robot name" hint="What the agent calls itself and what the app shows">
              <input
                value={settings.robot_name}
                onChange={(e) =>
                  setSettings({ ...settings, robot_name: e.target.value })
                }
              />
            </Field>
            <Field label="Profile" hint="The kind of robot this agent runs on">
              <select
                value={settings.robot_profile}
                onChange={(e) =>
                  setSettings({ ...settings, robot_profile: e.target.value })
                }
              >
                {["generic", "mochi", "jp01"].map((p) => (
                  <option key={p}>{p}</option>
                ))}
              </select>
            </Field>
        </Card>
      </SettingsPage>
    );
  if (page === "instructions" && settings)
    content = (
      <SettingsPage title="Instructions" hint={HINTS.instructions}>
        <div className="page-actions">{saveButton}</div>
        <Card title="Every conversation">
            <Field label="Standing instructions" hint="Added to the start of every conversation">
              <textarea
                rows={5}
                value={settings.agent.system_prompt}
                onChange={(e) => agent({ system_prompt: e.target.value })}
              />
            </Field>
            <Toggle
              label="Restore conversation context after restart"
              checked={settings.agent.persist_sessions}
              onChange={(b) => agent({ persist_sessions: b })}
            />
        </Card>
      </SettingsPage>
    );
  if (page === "helpers" && settings)
    content = (
      <SettingsPage title="Helpers" hint={HINTS.helpers}>
        <div className="page-actions">{saveButton}</div>
          <Card title="Delegation">
            <Toggle
              label="Allow the primary agent to delegate read-only work"
              checked={settings.agent.helpers_enabled}
              onChange={(b) => agent({ helpers_enabled: b })}
            />
            <Field label="Maximum helpers">
              <input
                type="number"
                min="1"
                max="4"
                value={settings.agent.helper_workers}
                onChange={(e) =>
                  agent({ helper_workers: Number(e.target.value) })
                }
              />
            </Field>
            <Field label="Helper timeout (seconds)">
              <input
                type="number"
                min="1"
                max="600"
                value={settings.agent.helper_timeout_s}
                onChange={(e) =>
                  agent({ helper_timeout_s: Number(e.target.value) })
                }
              />
            </Field>
            <p className="dim">
              Helpers return findings to the primary agent. They cannot delegate
              again or control physical devices.
            </p>
          </Card>
      </SettingsPage>
    );
  if (page === "appearance" && settings)
    content = (
      <SettingsPage title="App icon" hint={HINTS.appearance}>
        <div className="toolbar">
          <button
            onClick={() =>
              act(async () => {
                await api("/api/appearance", settings.appearance);
              }, "Appearance saved. The desktop icon and menu update automatically.")
            }
          >
            Save appearance
          </button>
        </div>
          <Card title="App icon">
            <p>
              Choose the Dock and sidebar icon. Both original designs and the current avatar are available.
            </p>
            <IdentityPicker slot="app" value={settings.appearance.app_icon} onChange={app_icon=>setSettings({...settings,appearance:{...settings.appearance,app_icon}})}/>
            <div className="original-mark">
              {MARK}
              <span>Previous Agent web mark, preserved for comparison.</span>
            </div>
          </Card>
      </SettingsPage>
    );
  if (page === "menubar" && settings)
    content = (
      <SettingsPage title="Menu bar" hint={HINTS.menubar}>
        <div className="toolbar">
          <button
            onClick={() =>
              act(async () => {
                await api("/api/appearance", settings.appearance);
              }, "Appearance saved. The desktop icon and menu update automatically.")
            }
          >
            Save appearance
          </button>
        </div>
          <Card title="Menu bar">
            <Field label="Menu icon" hint="The icon in the macOS menu bar">
              <IdentityPicker slot="menu" value={settings.appearance.menu_icon} onChange={menu_icon=>setSettings({...settings,appearance:{...settings.appearance,menu_icon}})}/>
            </Field>
            <Field label="Left-click menu" hint="What a click on that icon opens">
              <select
                value={settings.appearance.menu_style}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    appearance: {
                      ...settings.appearance,
                      menu_style: e.target.value as
                        "classic" | "control_center",
                    },
                  })
                }
              >
                <option value="control_center">Nexus control center</option>
                <option value="classic">Classic menu</option>
              </select>
            </Field>
            <p>
              The icon and menu layout are independent. Current avatar uses the same video output as your selected pack, with the original icon while it loads. Right-click always opens the classic menu. Quick Ask, task status,
              model, device and Stop use this robot’s primary agent.
            </p>
            <p>
              Open the installed Jaeger Agent app to see the native menu bar and
              Dock icon.
            </p>
          </Card>
          <Card title="Preview">
            <iframe
              title="Nexus menu preview"
              className="menu-preview"
              src="/?surface=menu"
            />
          </Card>
      </SettingsPage>
    );
  const extra = PAGES.find(p => p.id === page);
  if (extra) content = <div className="robot-ui"><extra.Page go={setPage} /></div>;
  // The same sections in both windows: the main window starts with the panel docked, the chat window with it floating.
  const item = (id: string, label: string, icon: string) => ({ id, label, icon });
  const under = <T,>(group: string, rows: T[]) => rows.map(row => ({ ...row, group }));   // rows under one folding caption in a section's panel
  const robotPages = (wanted: (id: string) => boolean) => PAGES.filter(p => wanted(p.id)).map(p => item(p.id, p.label, p.icon));
  const sections: ShellSection[] = [
    { id: "chat", title: "Chat", icon: "comment", controls: "conversation-history",
      // Pressing Chat opens the conversation, so the panel does not list it again: it holds the chats themselves.
      items: [{ ...item("chat", "Conversation", "comment"), hidden: true }, item("tasks", "Tasks & helpers", "workflow")],
      panel: (close, floating) => <ConversationHistory conversations={conversations} selected={state.session} busy={chatBusy} floating={floating} onChanged={setConversations}
        onSelect={id => { close(); void changeChat(id); }} onNew={() => { close(); void changeChat(); }} onClose={close} /> },
    { id: "avatar", title: "Avatar", icon: "character", items: [
      ...under("Packs", robotPages(id => ["avatars", "assets", "editors"].includes(id))), ...under("Playback", robotPages(id => ["outputs", "perform"].includes(id)))] },
    { id: "agent", title: "Agent", icon: "brain", items: [...under("Work", [item("workspace", "Workspace", "folder")]),
      ...under("Model", [item("models", "Models", "cpu"), item("memory", "Memory", "history")]),
      ...under("Abilities", [item("tools", "Tools", "wrench"), item("skills", "Skills", "sparkles"), item("integrations", "Integrations", "plug")])] },
    { id: "robot", title: "Robot", icon: "hardware", divider: true, items: [item("device", "This robot", "hardware"), ...robotPages(id => !AVATAR_PAGES.includes(id) && id !== "display-settings")] },
    { id: "settings", title: "Settings", icon: "settings", bottom: true,
      items: [...under("Robot", [item("settings", "Identity", "character"), item("instructions", "Instructions", "edit"), item("helpers", "Helpers", "workflow")]),
        ...under("App", [item("appearance", "App icon", "sparkles"), item("menubar", "Menu bar", "window"),
          ...robotPages(id => id === "display-settings").map(p => ({ ...p, label: "Display", icon: "display" })), item("voice", "Voice", "mic")])] },
  ];
  const brand = { name: "Jaeger", suffix: "Agent", mark: `/api/identity/app.png?icon=${settings?.appearance.app_icon || "legacy"}` };
  const newChat = () => { if (!chatBusy) void changeChat(); };
  // The foot of the rail: what the agent is connected to, and the robot's own avatar (it is the "user" of this app).
  const visit = (id: string) => { if (compact) openMain(id); else { location.hash = id; setPage(id as typeof page); } };
  const menus: ShellMenu[] = [
    { id: "context", label: "Context", icon: <ContextRing used={contextUsed(state, settings)} />, content: close => settings
      ? <ContextMenu state={state} settings={settings} busy={chatBusy} onSaved={(next, current) => { setSettings(next); setState(current); }}
          onNewChat={() => { close(); newChat(); }} onTasks={() => { close(); visit("tasks"); }} />
      : <div className="nx-pop-head">Loading…</div> },
    { id: "avatar-menu", label: state.robot_name || "Agent", icon: <img src={brand.mark} alt="" />, content: () => settings
      ? <AgentMenu state={state} settings={settings} onSaved={(next, current) => { setSettings(next); if (current) setState(current); }} />
      : <div className="nx-pop-head">Loading…</div> },
  ];
  if (compact) return (
    <AppShell id="jaeger-agent-chat" brand={brand} sections={sections} menus={menus} current="chat" defaultDocked={false} categoryClick="panel"
      onSelect={id => { if (id !== "chat") openMain(id); }}
      header={{ newLabel: "New chat", onNew: newChat,
        title: <><span className="chat-title" title={chatTitle}>{chatTitle}</span><span className="chat-status" role="status"><i data-ready={state.ready} />{state.status}</span></> }}>
      <div className="operator-page quick-chat">
        {(error || state.error) && <div className="banner error" role="alert">{error || state.error}</div>}
        <div className="page-body chat-body">{content}</div>
      </div>
    </AppShell>
  );
  return (
    <AppShell
      id="jaeger-agent"
      brand={brand}
      sections={sections}
      current={page}
      onSelect={(id) => {
        location.hash = id;
        setPage(id);
      }}
      header={{
        newLabel: "New chat or view",
        newMenu: close => <>
          <Row item={{ id: "new-chat", label: "New chat", icon: "edit", disabled: chatBusy, onSelect: () => { close(); location.hash = "chat"; setPage("chat"); newChat(); } }} />
          <span className="nx-sep" />
          <div className="nx-pop-head">Views beside the conversation</div>
          <Row item={{ id: "view-avatar", label: "Avatar", icon: "character", pressed: avatarVisible, onSelect: () => { location.hash = "chat"; setPage("chat"); toggleAvatar(); } }} />
          <Row item={{ id: "view-workspace", label: "Workspace", icon: "folder", pressed: workspaceVisible, onSelect: () => { location.hash = "chat"; setPage("chat"); toggleWorkspace(); } }} />
          <Row item={{ id: "view-activity", label: "Activity", icon: "workflow", pressed: activityVisible, onSelect: () => { location.hash = "chat"; setPage("chat"); toggleActivity(); } }} />
        </>,
        bottom: { open: trayOpen, onToggle: toggleTray, label: trayOpen ? "Hide the bottom tray" : "Show the bottom tray" },
        right: page === "chat" ? { open: activityVisible, onToggle: toggleActivity, label: activityVisible ? "Hide activity" : "Show activity" } : undefined,
      }}
      menus={menus}
      tray={<p className="tray-empty">The bottom tray. Nothing uses it yet.</p>}
    >
      <div className="operator-page">
        <h1 className="sr-only">{TITLES[page]}</h1>
        {(error || state.error) && (
          <div role="alert" className="banner error">
            {error || state.error}
            <button
              aria-label="Dismiss error"
              onClick={() => {
                setError("");
                setState((s) => ({ ...s, error: undefined }));
              }}
            >
              ×
            </button>
          </div>
        )}
        {notice && (
          <div role="status" className="banner">
            {notice}
            <button aria-label="Dismiss notice" onClick={() => setNotice("")}>
              ×
            </button>
          </div>
        )}
        <div className={page === "chat" ? "page-body chat-body" : "page-body"}>
          {content}
        </div>
      </div>
    </AppShell>
  );
}
