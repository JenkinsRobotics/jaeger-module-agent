import {SettingsSurface} from './settings/SettingsSurface';
import {ApprovalRequests} from './settings/ApprovalRequests';
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactNode
} from "react";
import { Activity, type ActivityEvent } from "./Activity";
import { AgentMenu } from "./AgentMenu";
import { AgentIcon } from "./AgentIcon";
import { Avatar } from "./Avatar";
import { type ChatMenu } from "./ChatControls";
import { Composer } from "./chat/Composer";
import { ScheduledNote, newestScheduled } from "./chat/ScheduledNote";
import { ChatWelcome } from "./chat/ChatWelcome";
import { BodySession } from "./robot/BodySession";
import type { Config as BodyConfig } from "./robot/agent";
import { heardLine } from "./events";
import { LiveWork } from "./chat/LiveWork";
import { useNextPrompt } from "./chat/useNextPrompt";
import { InlineActivity } from './chat/InlineActivity';
import { Efficiency } from './work/Efficiency';
import { ChatTabs } from "./ChatTabs";
import { ContextMenu, ContextRing, contextUsed } from "./ContextMenu";
import { ConversationHistory, type ConversationSummary } from "./ConversationHistory";
import { MessageActions } from "./MessageActions";
import { Panes } from "./Panes";
import { usePanelLayout } from "./panels/layout";
import { PanelMenu } from "./panels/PanelMenu";
import { ReplyMarkdown } from "./ReplyMarkdown";
import { Scheduled } from "./Scheduled";
import { Workspace } from "./Workspace";
import { WorkCenter } from "./work/WorkCenter";
import { api } from "./api";
import { AppShell, Row, type ShellMenu } from "./app-shell/AppShell";
import "./chat.css";
import { sections as buildSections } from "./navigation";
import { operatorPage } from './operator-pages';
import { TITLES } from './operator-pages/catalog';
import "./panes.css";
import "./robot/app.css";
import { Editors } from "./robot/pages/editors/Editors";
import { PAGES } from "./robot/pages/registry";
import { settingsRoute } from "./settings/SettingsRoutes";
import { SETTINGS_ALIASES, isSettingsRoute, settingsTarget } from "./settings/catalog";
import { usePreferences } from "./settings/preferences";
import type { Conversation, Settings, State, Turn } from './types';
import { useChatTabs } from "./useChatTabs";
import { useCommands } from './commands/useCommands';
import { parseCommand, messageText } from './commands/catalog';
import { CommandResult } from './commands/CommandResult';
export type * from './types';

export { api } from "./api";


export function App({ compact = false, body }: { compact?: boolean; body?: BodyConfig }) {
  return body ? <BodySession config={body} /> : <OperatorApp compact={compact} />;
}

function OperatorApp({ compact = false }: { compact?: boolean }) {
  const [route, setPage] = useState(() =>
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
  const page = SETTINGS_ALIASES[route] || route;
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
  usePreferences(settings?.app);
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
    () => !compact && localStorage.getItem("agent-avatar-visible") === "1",
  );
  const [draft, updateDraft] = useState("");
  const setDraft = (value: string) => { draftRef.current = value; updateDraft(value); };
  const [chatMenu, setChatMenu] = useState<ChatMenu>("");
  const [editing, setEditing] = useState(false);
  const [sending, setSending] = useState(false);
  const sendingRef = useRef(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [heard, setHeard] = useState("");   // the microphone's last catch, shown even when it was not answered
  const [hearing, setHearing] = useState<{ at: number; text: string }[]>([]);
  const [conversationUntil, setConversationUntil] = useState(0);   // epoch ms; until then no name is needed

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
      const initialDraft = sessionRef.current ? '' : draftRef.current;
      if (sessionRef.current) drafts.current.set(sessionRef.current, draftRef.current);
      sessionRef.current = session;
      setDraft(drafts.current.get(session) ?? initialDraft);
      setPending(null); setEditing(false); setChatMenu(""); setError(""); setNotice("");
    }
    setState(value.state); setHistory(value.history);
    setFeed(value.activity); setConversations(value.conversations);
    const activeUser = value.activity.find(e => e.request_id === value.state.current_request && e.event === 'user');
    if (activeUser && value.state.status === 'working') setPending(p => p?.id === activeUser.request_id ? p : { id: activeUser.request_id!, user: activeUser.text || '', answer: '' });
  }, []);
  useEffect(() => {
    let active = true;
    let retry: ReturnType<typeof setTimeout>;
    const load = () => Promise.all([
      api<Settings>("/api/settings"), refresh(),
    ]).then(([settings]) => {
      if (active) setSettings(settings);
    }).catch(() => {
      if (active) { setState(s => ({ ...s, status: "offline", ready: false })); retry = setTimeout(load, 2500); }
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
      if (e.session && e.session !== sessionRef.current) { void refresh(); return; }
      if (e.event === "user")
        setPending({ id: e.data?.request_id || "", user: e.text, answer: "" });
      if (e.event === "delta")
        setPending((p) => (p ? { ...p, answer: p.answer + e.text } : p));
      if (e.event === "assistant")
        setPending((p) => (p ? { ...p, answer: e.text } : p));
      if (e.event === "error") setError(e.text);
      const caught = heardLine(e);
      if (caught !== undefined) {
        setHeard(caught);
        if (e.event !== "state" || e.text !== "hearing you") setHearing(h => [{ at: Date.now(), text: caught }, ...h].slice(0, 30));
      }
      if (e.event === "followup") setConversationUntil(Number(e.data) * 1000 || 0);
      if (e.event === "queue" || e.event === "user" || e.event === "state") void api<State>('/api/state').then(setState).catch(() => {});
      if (e.event === "settings" || e.event === "appearance") void api<Settings>("/api/settings").then(setSettings).catch(() => { });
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
          "steer",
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

  const send = (steer?: boolean) => {
    if(parseCommand(draft)){void commands.run(draft);return;}
    if (sendingRef.current || !draft.trim() || !["ready", "working"].includes(state.status)) return;
    sendingRef.current = true; setSending(true);
    const text = draft;
    void act(async () => {
      const steering = steer ?? (state.status==='working' && commands.busyMode==='steer');
      const result = await api<{ delivery?: string }>(steering ? '/api/chat/steer' : '/api/chat', { text:messageText(text), session: state.session });
      commands.remember(text);
      if (draftRef.current === text) setDraft("");
      setEditing(false);
      if (steering && result.delivery === 'queued') setNotice('The active turn ended; your message is queued as a follow-up.');
      await refresh();
    }).finally(() => { sendingRef.current = false; setSending(false); });
  };
  const updateQueue = async (id: string, action: string, text?: string) => {
    await api('/api/chat/queue', { id, action, text, session: state.session });
    await refresh();
  };
  const scheduledControls = newestScheduled(history);
  const suggestion = useNextPrompt(state.session, history.at(-1)?.answer || "", state.status === "ready" && !pending && page === "chat", !!settings?.app?.suggest_next_message);
  const chatBusy = changingChat || state.queued > 0 || ["working", "starting", "switching", "connecting", "offline"].includes(state.status);
  const changeChat = (session?: string) => act(async () => {
    setChangingChat(true);
    try {
      await api(session ? "/api/conversation/select" : "/api/topic", session ? { session } : {});
      await refresh();
    } finally { setChangingChat(false); }
  });
  const chatTitle = conversations.find(c => c.id === state.session)?.title || "New chat";
  // The conversation is a panel like the others: it can be closed, and an app can open on its avatar instead.
  const [chatVisible, setChatVisible] = useState(() => localStorage.getItem("agent-chat-visible") !== "0");
  const toggleChat = () => { setChatVisible(!chatVisible); localStorage.setItem("agent-chat-visible", chatVisible ? "0" : "1"); };
  const openOnAvatar = !!settings?.app?.open_on_avatar;
  useEffect(() => {
    // First launch only: after that the panels the person left open are the ones they get.
    if (!openOnAvatar || compact || localStorage.getItem("agent-chat-visible") !== null) return;
    localStorage.setItem("agent-chat-visible", "0"); localStorage.setItem("agent-avatar-visible", "1");
    setChatVisible(false); setAvatarVisible(true);
  }, [openOnAvatar, compact]);
  const toggleAvatar = () => { setAvatarVisible(!avatarVisible); localStorage.setItem("agent-avatar-visible", avatarVisible ? "0" : "1"); };
  // The header's right-panel toggle: the activity panel beside the conversation.
  const [activityVisible, setActivityVisible] = useState(() => localStorage.getItem("agent-activity-visible") === "1");
  const [trayOpen, setTrayOpen] = useState(() => localStorage.getItem("agent-tray-open") === "1");
  const toggleTray = () => { setTrayOpen(!trayOpen); localStorage.setItem("agent-tray-open", trayOpen ? "0" : "1"); };
  const [workspaceVisible, setWorkspaceVisible] = useState(() => localStorage.getItem("agent-workspace-visible") === "1");
  const toggleWorkspace = () => { setWorkspaceVisible(!workspaceVisible); localStorage.setItem("agent-workspace-visible", workspaceVisible ? "0" : "1"); };
  const panelLayout = usePanelLayout(["chat", "avatar", "workspace", "activity"]);
  const toggleActivity = () => { setActivityVisible(!activityVisible); localStorage.setItem("agent-activity-visible", activityVisible ? "0" : "1"); };
  const openMain = (page: string) => {
    const bridge = (window as unknown as { pywebview?: { api?: { open_page: (page: string) => Promise<void> } } }).pywebview?.api;
    if (bridge) void bridge.open_page(page).catch(e => setError(String(e)));
    else window.open(`/#${page}`, "jaeger-agent");
  };
  const { tabs, closeTab } = useChatTabs(conversations, state.session, chatBusy, id => void changeChat(id));
  const commands = useCommands({session:state.session,refresh,
    consume:text=>{if(draftRef.current===text)setDraft('');},
    controls:(menu,next)=>{setSettings(next);setChatMenu(menu);},
    navigate:id=>{if(compact)openMain(id);else{location.hash=id;setPage(id);}},
    saved:(next,current)=>{setSettings(next);setState(current);},
  });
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
              <ChatWelcome />
            )}
            {history.filter(t=>t.id>commands.hiddenBefore).map((t) => (
              <div key={t.id} className="exchange">
                <div className="msg user">{t.user}</div>
                <div className="user-actions"><MessageActions text={t.user} onEdit={() => { setDraft(t.user); setEditing(true); document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus(); }} /></div>
                {settings?.app?.show_chat_activity && <InlineActivity events={feed} requestId={t.request_id}/>}
                <div className="msg assistant">
                  <ReplyMarkdown text={t.answer || t.error || "Turn ended without a spoken reply."} streaming={false} />
                  {t.outcome !== "completed" && <small>{t.outcome}</small>}
                  <MessageActions text={t.answer || t.error || ""} onRead={state.voice && t.answer ? () => api("/api/read", { text: t.answer }) : undefined} />
                </div>
                <ScheduledNote turn={t} controls={scheduledControls.has(t.id)} onChanged={() => void refresh()} />
              </div>
            ))}
            {pending && (
              <div className="exchange">
                <div className="msg user">{pending.user}</div>
                {settings?.app?.show_chat_activity && <InlineActivity events={feed} requestId={pending.id}/>}
                <div className="msg assistant">
                  {pending.answer && <ReplyMarkdown text={pending.answer} streaming />}
                </div>
              </div>
            )}
            <div ref={bottom} />
          </div>
          <CommandResult result={commands.result} busy={commands.busy} onAction={commands.action} onClose={commands.dismiss}/>
          <LiveWork state={state} events={feed} heard={heard} onQueue={updateQueue} onDetails={() => { setActivityVisible(true); localStorage.setItem('agent-activity-visible', '1'); }} />
          <Composer draft={draft} setDraft={setDraft} editing={editing} cancelEdit={() => { setEditing(false); setDraft(''); }}
            state={state} settings={settings} menu={chatMenu} setMenu={setChatMenu} busy={chatBusy} sending={sending} send={send}
            commandBusy={commands.busy} busyMode={commands.busyMode} recall={commands.recall} suggestion={suggestion}
            stop={() => void act(() => api('/api/stop', {}))} onSaved={(next, current) => { setSettings(next); setState(current); }}
            onPage={id => { if (compact) openMain(id); else { location.hash = id; setPage(id); } }} onError={setError} />
        </section>
      </>);
      // The page's views, side by side, each opened and closed from the header.
      return <Panes id={compact ? "chat-window" : "chat"} panes={([
        // ponytail: with every panel closed the conversation shows, so the page is never blank.
        ...(compact || chatVisible || !(avatarVisible || workspaceVisible || activityVisible) ? [{ id: "chat", title: "Conversation", content: chat }] : []),
        ...(avatarVisible && settings ? [{
          id: "avatar", title: "Avatar", content:
            <Avatar settings={settings.avatar} onSettings={(avatar) => setSettings({ ...settings, avatar })} onClose={toggleAvatar} />
        }] : []),
        ...(!compact && workspaceVisible ? [{ id: "workspace", title: "Workspace", content: <Workspace tick={`${state.status}${state.queued}`} /> }] : []),
        ...(activityVisible ? [{ id: "activity", title: "Activity", content: <Activity events={feed} hearing={hearing} conversationUntil={conversationUntil} nameNeeded={!!settings?.voice?.duplex?.wake_word} micOn={!!settings?.voice?.microphone_enabled} /> }] : []),
      ]).sort((a, b) => panelLayout.order.indexOf(a.id) - panelLayout.order.indexOf(b.id))} />;
    })();
  if (page === "workspace") content = <Panes id="workspace" panes={[{ id: "workspace", title: "Workspace", content: <Workspace tick={`${state.status}${state.queued}`} /> }]} />;
  if (page === 'efficiency') content = <Efficiency/>;

  if (page === "tasks") content = <Panes id="tasks" panes={[{ id: "tasks", title: "Tasks", content: <Workspace key="tasks" tick={`${state.status}${state.queued}`} initialTab="tasks" /> }]} />;
  if (page === "board" || page === "subagents" || page === "cadence" || page === "proposals") content = <WorkCenter view={page} tick={`${state.status}${state.queued}`} />;

  if (settings) content = operatorPage(page, { settings, setSettings, state, act, refresh, setError }) || content;
  const extra = PAGES.find(p => p.id === page);
  if (extra) content = <div className="robot-ui"><extra.Page go={id => { const raw = id === "home" ? "chat" : id; const target = isSettingsRoute(route) ? settingsTarget(raw) : raw; location.hash = target; setPage(target); }} /></div>;
  if (page === "goals") content = <Workspace key="goals" tick={`${state.status}${state.queued}`} initialTab="goals" />;
  if (page === "scheduled") content = <Scheduled />;
  if (["scenes", "sequences", "bitmaps"].includes(page)) content = <div className="robot-ui"><Editors key={page} initialKind={page === "scenes" ? "scene" : page === "bitmaps" ? "bitmap" : "mscript"} go={id => { location.hash = id === "home" ? "perform" : id; }} /></div>;
  content = settingsRoute(page) || content;
  if (isSettingsRoute(route)) content = <SettingsSurface>{content}</SettingsSurface>;
  const sections = buildSections((close, floating) => <ConversationHistory conversations={conversations} selected={state.session} busy={chatBusy} floating={floating} onChanged={setConversations}
    onSelect={id => { close(); void changeChat(id); }} onNew={() => { close(); void changeChat(); }} onClose={close} />);
  const [brandName, ...brandRest] = (state.app_name || "Jaeger Agent").split(" ");
  const brand = { name: brandName, suffix: brandRest.join(" "), mark: `/api/identity/app.png?icon=${settings?.appearance.app_icon || "legacy"}` };
  const newChat = () => { if (!chatBusy) void changeChat(); };
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey)) return;
      if (e.key === ",") { e.preventDefault(); location.hash = "settings-home"; }
      if (e.shiftKey && e.key.toLowerCase() === "n" && !chatBusy) { e.preventDefault(); newChat(); }
    }; window.addEventListener("keydown", key); return () => window.removeEventListener("keydown", key);
  }, [chatBusy]);
  // The foot of the rail: what the agent is connected to, and the robot's own avatar (it is the "user" of this app).
  const visit = (id: string) => { if (compact) openMain(id); else { location.hash = id; setPage(id as typeof page); } };
  const menus: ShellMenu[] = [
    {
      id: "context", label: "Context", icon: <ContextRing used={contextUsed(state, settings)} />, content: close => settings
        ? <ContextMenu state={state} settings={settings} busy={chatBusy} onSaved={(next, current) => { setSettings(next); setState(current); }}
          onNewChat={() => { close(); newChat(); }} onTasks={() => { close(); visit("tasks"); }} />
        : <div className="nx-pop-head">Loading…</div>
    },
    {
      id: "avatar-menu", label: state.robot_name || "Agent", icon: <AgentIcon name={state.robot_name || "Agent"} avatar={settings?.avatar} pack={settings?.appearance.agent_icon_pack} />, content: () => settings
        ? <AgentMenu state={state} settings={settings} onSaved={(next, current) => { setSettings(next); if (current) setState(current); }} />
        : <div className="nx-pop-head">Loading…</div>
    },
  ];
  if (compact) return (
    <AppShell id="jaeger-agent-chat" brand={brand} sections={sections} menus={menus} current="chat" defaultDocked={false} categoryClick="panel"
      onSelect={id => { if (id !== "chat") openMain(id); }}
      header={{
        newLabel: "New chat", onNew: newChat,
        title: <><span className="chat-title" title={chatTitle}>{chatTitle}</span><span className="chat-status" role="status"><i data-ready={state.ready} />{state.status}</span></>
      }}>
      <div className="operator-page quick-chat"><ApprovalRequests/>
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
      current={route}
      onSelect={(id) => {
        location.hash = id;
        setPage(id);
      }}
      header={{
        newLabel: "New chat or view",
        newMenu: close => <>
          <Row item={{ id: "new-chat", label: "New chat", icon: "edit", disabled: chatBusy, onSelect: () => { close(); location.hash = "chat"; setPage("chat"); newChat(); } }} />
          <span className="nx-sep" />
          <div className="nx-pop-head">Views</div>
          <Row item={{ id: "view-chat", label: "Conversation", icon: "comment", pressed: chatVisible, onSelect: () => { location.hash = "chat"; setPage("chat"); toggleChat(); } }} />
          <Row item={{ id: "view-avatar", label: "Avatar", icon: "character", pressed: avatarVisible, onSelect: () => { location.hash = "chat"; setPage("chat"); toggleAvatar(); } }} />
          <Row item={{ id: "view-workspace", label: "Workspace", icon: "folder", pressed: workspaceVisible, onSelect: () => { location.hash = "chat"; setPage("chat"); toggleWorkspace(); } }} />
          <Row item={{ id: "view-activity", label: "Activity", icon: "workflow", pressed: activityVisible, onSelect: () => { location.hash = "chat"; setPage("chat"); toggleActivity(); } }} />
        </>,
        bottom: { open: trayOpen, onToggle: toggleTray, label: trayOpen ? "Hide the bottom tray" : "Show the bottom tray" },
        layoutMenu: () => <PanelMenu look={panelLayout.look} setLook={panelLayout.setLook} move={panelLayout.move}
          panels={[{ id: "chat", title: "Conversation", icon: "comment", shown: chatVisible, toggle: toggleChat },
            { id: "avatar", title: "Avatar", icon: "character", shown: avatarVisible, toggle: toggleAvatar },
            { id: "workspace", title: "Workspace", icon: "folder", shown: workspaceVisible, toggle: toggleWorkspace },
            { id: "activity", title: "Activity", icon: "workflow", shown: activityVisible, toggle: toggleActivity },
          ].sort((a, b) => panelLayout.order.indexOf(a.id) - panelLayout.order.indexOf(b.id))} />,
        right: page === "chat" ? { open: activityVisible, onToggle: toggleActivity, label: activityVisible ? "Hide activity" : "Show activity" } : undefined,
      }}
      menus={menus}
      tray={<p className="tray-empty">The bottom tray. Nothing uses it yet.</p>}
    >
      <div className="operator-page"><ApprovalRequests/>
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
