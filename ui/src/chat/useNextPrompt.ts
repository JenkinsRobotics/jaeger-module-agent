import { useEffect, useState } from "react";
import { api } from "../api";

/** One suggested next message for the newest reply, or "". Failures and slow answers are silent. */
export function useNextPrompt(session: string | undefined, reply: string, ready: boolean, enabled: boolean) {
  const [hint, setHint] = useState<{ session?: string; reply: string; text: string }>();
  useEffect(() => {
    if (!enabled || !ready || !reply) return;
    let active = true;
    const timer = window.setTimeout(() => {
      void api<{ suggestion?: string }>("/api/chat/suggest", { reply: reply.slice(-1600) }).then(result => {
        const text = result.suggestion?.trim();
        if (active && text && text.length <= 240) setHint({ session, reply, text });
      }, () => undefined);
    }, 700);
    return () => { active = false; window.clearTimeout(timer); };
  }, [session, reply, ready, enabled]);
  return enabled && ready && hint && hint.session === session && hint.reply === reply ? hint.text : "";
}
