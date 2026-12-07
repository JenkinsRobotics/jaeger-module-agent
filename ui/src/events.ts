/** The loop's events, read once and shared: the same stream the hosts read, shaped for the feed and the chat. */
export type LoopEvent = { event?: string; text?: string; data?: unknown; [k: string]: unknown };

export const FEED_SKIP = new Set(["audio", "voiced", "done"]);   // sound payloads and timing ticks: noise in a reading feed

export const feedLabel = (e: LoopEvent): string =>
  ({ user: "heard", assistant: "says", tool: "tool", feeling: "feeling" } as Record<string, string>)[e.event ?? ""] ?? e.event ?? "";

export const feedBody = (e: LoopEvent): string => {
  const brief = (v: unknown): string => {
    if (v == null || v === "") return "";
    const t = typeof v === "string" ? v : JSON.stringify(v);
    return t.length > 220 ? t.slice(0, 220) + "…" : t;
  };
  if (e.event === "tool") return [e.text, brief((e.data as { value?: unknown })?.value ?? e.data)].filter(Boolean).join(" · ");
  return brief(e.text) || brief(e.data);
};

/** What the microphone just picked up and what became of it, for the line under the chat; undefined leaves the line as it is. */
export const heardLine = (e: LoopEvent): string | undefined => {
  const said = e.text ? `“${e.text}”` : "";
  if (e.event === "state" && e.text === "hearing you") return "Hearing you…";
  if (e.event === "state" && e.text?.startsWith("overheard")) return "Heard that, judged it was not said to me";
  if (e.event === "live" && e.text) return `Heard ${said}`;
  if (e.event === "overheard") return `Heard ${said}, not answered: my name was not said`;
  if (e.event === "environment") return e.text ? `Heard ${said}, ignored as noise` : "Heard a sound, no words";
  if (e.event === "self") return "Heard my own voice, ignored";
  return undefined;
};
