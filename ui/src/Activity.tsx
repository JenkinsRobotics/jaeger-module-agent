export type ActivityEvent = {
  id?: number;
  request_id?: string;
  event?: string;
  text?: string;
  data?: unknown;
  at?: number;
};
type Step = { key: string; label: string; events: ActivityEvent[] };
const data = (event: ActivityEvent) =>
  (event.data || {}) as Record<string, unknown>;
function detail(event: ActivityEvent) {
  const value = data(event).detail;
  if (typeof value !== "string") return data(event);
  try {
    return JSON.parse(value);
  } catch {
    return { detail: value };
  }
}
function Tree({ events }: { events: ActivityEvent[] }) {
  const steps: Step[] = [];
  const pending = new Map<string, Step>();
  for (const [i, event] of events.entries()) {
    if (event.event === "tool") {
      let step = pending.get(event.text || "");
      if (data(event).phase === "start" || !step) {
        step = { key: `tool-${i}`, label: `Tool · ${event.text}`, events: [] };
        steps.push(step);
        pending.set(event.text || "", step);
      }
      step.events.push(event);
      if (data(event).phase === "result") pending.delete(event.text || "");
    } else if (
      event.event === "thinking" ||
      event.event === "model_step" ||
      event.event === "helper" ||
      event.event === "error"
    ) {
      steps.push({
        key: `event-${i}`,
        label:
          event.event === "thinking"
            ? "Reasoning"
            : event.event === "helper"
              ? "Helper"
              : event.event === "error"
                ? "Error"
                : event.text || "Model round",
        events: [event],
      });
    }
  }
  return (
    <div className="activity-steps">
      {steps.map((step) => {
        const last = step.events[step.events.length - 1];
        const result = step.events.find((e) => data(e).phase === "result");
        return (
          <details key={step.key} className="activity-step">
            <summary>
              <span>{step.label}</span>
              {step.label.startsWith("Tool") && (
                <small>
                  {result
                    ? detail(result).ok
                      ? "completed"
                      : "failed"
                    : data(last).phase === "done"
                      ? "completed"
                      : "running"}
                </small>
              )}
            </summary>
            {step.events
              .filter((e) => data(e).phase !== "done")
              .map((e, i) => (
                <div key={i}>
                  {e.event === "tool" ? (
                    <>
                      <b>
                        {data(e).phase === "start" ? "Arguments" : "Result"}
                      </b>
                      <pre>{JSON.stringify(detail(e), null, 2)}</pre>
                    </>
                  ) : e.event === "helper" ? (
                    <pre>{JSON.stringify(e.data, null, 2)}</pre>
                  ) : (
                    <pre>{e.text}</pre>
                  )}
                </div>
              ))}
          </details>
        );
      })}
      {!steps.length && (
        <p className="dim">{events.some(e => e.event === "done") ? "Completed without model or tool steps." : "Waiting for the model’s first step…"}</p>
      )}
    </div>
  );
}
export function Activity({ events }: { events: ActivityEvent[] }) {
  const groups = new Map<string, ActivityEvent[]>();
  for (const event of events) {
    if (!event.request_id) continue;
    const list = groups.get(event.request_id) || [];
    list.push(event);
    groups.set(event.request_id, list);
  }
  const turns = Array.from(groups.entries()).reverse();
  return (
    <section className="card activity">
      <h2>Activity</h2>
      <p className="dim">Model progress, tool calls and helper tasks</p>
      <div className="activity-tree" aria-label="Agent activity">
        {!turns.length && (
          <p className="dim">Activity appears when the agent starts a task.</p>
        )}
        {turns.map(([id, items], i) => (
          <details className="activity-turn" key={id} open={i === 0}>
            <summary>
              <span>
                {items.find((e) => e.event === "user")?.text || "Agent task"}
              </span>
              <small>
                {items.some((e) => e.event === "done")
                  ? "Finished"
                  : "In progress"}
              </small>
            </summary>
            <Tree events={items} />
          </details>
        ))}
      </div>
    </section>
  );
}
