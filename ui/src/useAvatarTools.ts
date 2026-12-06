/** What the avatar's look can be shown as and told to do, and the two calls that change it. Shared by the buttons on the view and the floating bar. */
import { useEffect, useState } from "react";
import { api } from "./api";

export type View = { turn: number; full: boolean; zoom: number; can?: { turn?: boolean; full?: boolean } };
export type Offers = Partial<Record<"emotions" | "reactions" | "actions", string[]>>;
export type AvatarToolsState = ReturnType<typeof useAvatarTools>;

/** `look` changes when the avatar does, so the buttons are the new look's. */
export function useAvatarTools(look: string) {
  const [tools, setTools] = useState<{ view: View | null; offers: Offers }>({ view: null, offers: {} });
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    const load = () => api<{ view: View | null; offers: Offers }>("/api/avatar/tools").then(next => { if (current) setTools(next); }, () => undefined);
    void load();
    const again = setTimeout(load, 4000);        // a live look says what it offers once its page has loaded
    return () => { current = false; clearTimeout(again); };
  }, [look]);
  const frame = (change: Partial<View>) => api<View>("/api/avatar/view", change)
    .then(next => { setError(""); setTools(t => ({ ...t, view: t.view ? { ...t.view, ...next } : t.view })); }, e => setError((e as Error).message));
  const act = (op: string, value: string) => api<{ ok: boolean; error?: string }>("/api/avatar/act", { op, value })
    .then(result => setError(result.ok ? "" : result.error || "She could not do that"), e => setError((e as Error).message));
  return { ...tools, error, frame, act };
}
