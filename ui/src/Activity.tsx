import { useEffect, useMemo, useState } from "react";
import { StepList } from "./activity/StepList";
import {
  matches,
  turns,
  type ActivityEvent,
  type Filter,
  type ToolStep,
} from "./activity/model";
export type { ActivityEvent } from "./activity/model";

export type Heard = { at: number; text: string };

/** What the microphone caught, what became of it, and whether a conversation is open. */
function Hearing({ hearing, conversationUntil, nameNeeded, micOn }: { hearing: Heard[]; conversationUntil: number; nameNeeded: boolean; micOn: boolean }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (conversationUntil <= Date.now()) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [conversationUntil]);
  const left = Math.ceil((conversationUntil - Math.max(now, Date.now())) / 1000);
  const state = !micOn ? "Microphone off"
    : left > 0 ? `In a conversation: it answers without its name for another ${left} s`
    : nameNeeded ? "Not in a conversation: say its name to start one"
    : "Not in a conversation: it judges whether what it hears is meant for it";
  return (
    <details className="activity-turn" open>
      <summary><span>Hearing</span><small role="status">{state}</small></summary>
      <div>
        {!hearing.length && <p className="dim">Nothing heard yet since this window opened.</p>}
        {hearing.map((h) => (
          <p className="dim" key={h.at + h.text}>
            {new Date(h.at).toLocaleTimeString()} · {h.text}
          </p>
        ))}
      </div>
    </details>
  );
}

export function Activity({ events, hearing, conversationUntil = 0, nameNeeded = false, micOn = false }: {
  events: ActivityEvent[]; hearing?: Heard[]; conversationUntil?: number; nameNeeded?: boolean; micOn?: boolean }) {
  const [filter, setFilter] = useState<Filter>("All"),
    [query, setQuery] = useState("");
  const groups = useMemo(() => turns(events), [events]);
  const filtered = filter !== "All" || Boolean(query.trim());
  const visible = groups
    .map((turn) => ({
      ...turn,
      visible: turn.steps.filter((step) => matches(step, filter, query.trim())),
    }))
    .filter((turn) => !filtered || turn.visible.length > 0);
  return (
    <section className="card activity">
      <h2>Activity</h2>
      <p className="dim">Tools, commands, file changes and helper work</p>
      <div className="activity-filters">
        <input
          type="search"
          aria-label="Search activity"
          placeholder="Search activity…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <select
          aria-label="Activity filter"
          value={filter}
          onChange={(e) => setFilter(e.target.value as Filter)}
        >
          {["All", "Tools", "Files", "Commands", "Errors"].map((value) => (
            <option key={value}>{value}</option>
          ))}
        </select>
      </div>
      {hearing && <Hearing hearing={hearing} conversationUntil={conversationUntil} nameNeeded={nameNeeded} micOn={micOn} />}
      <div className="activity-tree" aria-label="Agent activity">
        {!visible.length && (
          <p className="dim">
            {groups.length
              ? "No activity matches these filters."
              : "Activity appears when the agent starts a task."}
          </p>
        )}
        {visible.map((turn, index) => {
          const tools = turn.steps.filter(
            (step): step is ToolStep => step.kind === "tool",
          );
          const files = new Set(
            tools.flatMap((step) => step.files.map((file) => file.path)),
          ).size;
          return (
            <details
              className="activity-turn"
              key={turn.id}
              open={index === 0 || filtered}
            >
              <summary>
                <span>{turn.title}</span>
                <small>
                  {turn.status}
                  {tools.length
                    ? ` · ${tools.length} tool ${tools.length === 1 ? "call" : "calls"}`
                    : ""}
                  {files ? ` · ${files} ${files === 1 ? "file" : "files"}` : ""}
                </small>
              </summary>
              <div>
                <StepList steps={turn.visible}/>
                {!turn.steps.length && (
                  <p className="dim">
                    {turn.status === "In progress"
                      ? "Waiting for the first recorded step…"
                      : "No detailed steps were recorded for this turn."}
                  </p>
                )}
              </div>
            </details>
          );
        })}
      </div>
    </section>
  );
}
