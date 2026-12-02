// A display window (/?surface=display): the avatar the agent wears, filling a window of its own. It follows the
// avatar when it is changed or restarted. Opened from the avatar view or the Outputs page.
import { useEffect, useState } from "react";
import { api } from "./api";

type View = { enabled: boolean; url: string; error: string };

export function DisplayWindow() {
  const [view, setView] = useState<View>();
  useEffect(() => {
    const read = () => api<View>("/api/avatar").then(setView, () => undefined);
    read(); const timer = setInterval(read, 3000);
    return () => clearInterval(timer);
  }, []);
  const why = !view ? "Waiting for the avatar…" : !view.enabled ? "The avatar is turned off." : view.error || "The avatar has no stream yet.";
  return view?.url
    ? <iframe title="Avatar" src={view.url} style={{ position: "fixed", inset: 0, width: "100%", height: "100%", border: 0, background: "#000" }} />
    : <p role="status" style={{ position: "fixed", inset: 0, display: "grid", placeItems: "center", margin: 0, background: "#000", color: "#9aa0a6", font: "13px system-ui" }}>{why}</p>;
}
