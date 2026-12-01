import { useEffect, useState } from "react";
import { api } from "./App";

function openPage(page: string) {
  const native = (
    window as unknown as {
      webkit?: {
        messageHandlers?: {
          jaeger?: { postMessage: (value: unknown) => void };
        };
      };
    }
  ).webkit?.messageHandlers?.jaeger;
  if (native) native.postMessage({ page });
  else
    window.open(
      page === "rich-tui" ? "/?surface=tui" : `/#${page}`,
      "jaeger-agent",
    );
}

export function Menu() {
  const [state, setState] = useState({
    status: "connecting",
    model: "",
    queued: 0,
    robot_name: "Jaeger",
    ready: false,
  });
  const [device, setDevice] = useState<{
    cpu_percent?: number;
    ram_percent?: number;
  }>({});
  const [tasks, setTasks] = useState<
    { id: string; task: string; status: string }[]
  >([]);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    const refresh = () => {
      Promise.all([
        api<typeof state>("/api/state"),
        api<typeof device>("/api/device"),
        api<typeof tasks>("/api/tasks"),
      ])
        .then(([s, d, t]) => {
          setState(s);
          setDevice(d);
          setTasks(t.slice(0, 3));
        })
        .catch((e) => setError(String(e)));
    };
    refresh();
    const timer = setInterval(refresh, 2500);
    return () => clearInterval(timer);
  }, []);
  async function action(path: string, body: unknown = {}) {
    try {
      setError("");
      await api(path, body);
    } catch (e) {
      setError(String(e));
    }
  }
  return (
    <div className="menu-surface">
      <header>
        <img src="/identity/legacy-app.png" alt="" />
        <div>
          <strong>Jaeger Agent</strong>
          <small>
            {state.robot_name} · {state.status}
          </small>
        </div>
        <button onClick={() => openPage("chat")}>Open</button>
      </header>
      <div className="menu-stats">
        <span>
          CPU <b>{device.cpu_percent ?? "—"}%</b>
        </span>
        <span>
          RAM <b>{device.ram_percent ?? "—"}%</b>
        </span>
        <span>
          Tasks <b>{state.queued}</b>
        </span>
      </div>
      <p className="menu-model">{state.model || "Choose a model to begin"}</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void action("/api/chat", { text: draft });
          setDraft("");
        }}
      >
        <label htmlFor="quick-ask">Quick Ask</label>
        <textarea
          id="quick-ask"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="Ask your robot…"
        />
        <button
          disabled={
            !draft.trim() || !["ready", "working"].includes(state.status)
          }
        >
          Send
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
      <div className="menu-grid">
        <button onClick={() => openPage("tasks")}>Tasks & helpers</button>
        <button onClick={() => openPage("device")}>This robot</button>
        <button onClick={() => openPage("models")}>Models</button>
        <button onClick={() => openPage("settings")}>Settings</button>
        <button onClick={() => openPage("rich-tui")}>Rich TUI</button>
      </div>
      <div className="menu-tasks">
        {tasks.map((t) => (
          <button key={t.id} onClick={() => openPage("tasks")}>
            <span>{t.task}</span>
            <small>{t.status}</small>
          </button>
        ))}
      </div>
      <footer>
        <button
          onClick={() => action("/api/start")}
          disabled={["starting", "working"].includes(state.status)}
        >
          Start / reload
        </button>
        <button onClick={() => action("/api/stop")}>Stop agent work</button>
      </footer>
    </div>
  );
}
