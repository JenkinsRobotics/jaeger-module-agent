// Rich TUI: the windowed terminal-style surface from Mochi's original rich_tui.
// Original banner/palette retained; transport now attaches to Agent's one runtime.
import { useEffect, useRef, useState } from "react";
import { api } from "./App";
import "./rich-tui.css";

type Turn = {
  id: number;
  user: string;
  answer: string;
  outcome: string;
  error?: string;
};
export function RichTUI() {
  const [banner, setBanner] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [state, setState] = useState({
    robot_name: "Jaeger",
    status: "connecting",
    model: "",
    queued: 0,
    session: "",
  });
  const [draft, setDraft] = useState("");
  const [message, setMessage] = useState("");
  const [delta, setDelta] = useState("");
  const [activity, setActivity] = useState("");
  const [hiddenBefore, setHiddenBefore] = useState(0);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    fetch("/identity/rich-tui-banner.txt")
      .then((r) => r.text())
      .then(setBanner);
    const refresh = () =>
      api<{history: Turn[]; state: typeof state}>("/api/conversation")
        .then(value => {
          setTurns(value.history);
          setState(s => {
            if (s.session !== value.state.session) setHiddenBefore(0);
            return value.state;
          });
        })
        .catch((e) => setMessage(String(e)));
    void refresh();
    const timer = setInterval(refresh, 2000);
    const events = new EventSource("/events");
    events.onmessage = (e) => {
      const item = JSON.parse(e.data);
      if (item.event === "delta") setDelta((d) => d + item.text);
      if (item.event === "user") setDelta("");
      if (item.event === "tool")
        setActivity(`${item.text} · ${item.data?.phase || ""}`);
      if (item.event === "done" || item.event === "resync" || item.event === "conversation") {
        setDelta("");
        setActivity("");
        void refresh();
      }
    };
    return () => {
      clearInterval(timer);
      events.close();
    };
  }, []);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [turns.length, delta]);
  async function send() {
    const text = draft.trim();
    if (!text) return;
    setDraft("");
    setMessage("");
    try {
      if (text === "/help")
        setMessage(
          "/new — new conversation · /clear — clear this screen · /copy — copy last reply · /sessions — show saved turns · /stop — interrupt agent · /help — commands",
        );
      else if (text === "/clear")
        setHiddenBefore(turns[turns.length - 1]?.id || 0);
      else if (text === "/new") {
        await api("/api/topic", {});
        setHiddenBefore(turns[turns.length - 1]?.id || 0);
        setMessage("New conversation. Saved facts and history retained.");
      } else if (text === "/copy") {
        await navigator.clipboard.writeText(
          turns[turns.length - 1]?.answer || "",
        );
        setMessage("Last reply copied.");
      } else if (text === "/sessions") {
        setHiddenBefore(0);
        setMessage(
          "Showing saved turns for this robot’s primary conversation.",
        );
      } else if (text === "/stop") await api("/api/stop", {});
      else if (text.startsWith("/")) setMessage("Unknown command. Type /help.");
      else await api("/api/chat", { text, session: state.session });
    } catch (e) {
      setMessage(String(e));
    }
  }
  return (
    <div className="rich-tui">
      <header>
        jros · {state.robot_name} · {state.model || "local"}
        <span>Rich TUI</span>
      </header>
      <main aria-label="Rich TUI transcript">
        <pre className="rich-banner">{banner}</pre>
        <p className="rich-tagline">
          ✦ real-world local agentic agent framework ✦
        </p>
        {turns
          .filter((t) => t.id > hiddenBefore)
          .map((t) => (
            <section key={t.id}>
              <p className="rich-user">❯ {t.user}</p>
              <pre>{t.error || t.answer}</pre>
              {t.outcome !== "completed" && <small>{t.outcome}</small>}
            </section>
          ))}
        {delta && <pre aria-live="polite">{delta}</pre>}
        {message && <p role="status">{message}</p>}
        <div ref={end} />
      </main>
      <footer>
        {activity || `${state.status} · ${state.queued} queued`}
        {state.status === "working" && (
          <button
            onClick={() =>
              api("/api/stop", {}).catch((e) => setMessage(String(e)))
            }
          >
            Stop
          </button>
        )}
      </footer>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
      >
        <span>❯</span>
        <input
          aria-label="Rich TUI message"
          placeholder={`Message ${state.robot_name}…   (/help for commands)`}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          list="rich-commands"
        />
        <datalist id="rich-commands">
          {["/help", "/new", "/clear", "/copy", "/sessions", "/stop"].map(
            (c) => (
              <option key={c} value={c} />
            ),
          )}
        </datalist>
        <button disabled={!draft.trim()}>Send</button>
      </form>
    </div>
  );
}
