/** Closes the loop on a scheduled message: the reader can confirm or pause it where it appears. */
import { useState } from "react";
import { api } from "../api";
import type { Turn } from "../types";

/** Only the newest message of each schedule carries the controls. */
export function newestScheduled(history: Turn[]) {
  const newest = new Map<string, number>();
  for (const turn of history) if (turn.schedule) newest.set(turn.schedule.name, turn.id);
  return new Set(newest.values());
}

export function ScheduledNote({ turn, controls, onChanged }: { turn: Turn; controls: boolean; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const schedule = turn.schedule;
  if (!schedule) return null;
  const open = ["active", "paused"].includes(schedule.status);
  const set = (status: string) => {
    setBusy(true);
    setError("");
    api("/api/schedules/state", { name: schedule.name, status })
      .then(onChanged)
      .catch((e) => setError(String(e.message || e)))
      .finally(() => setBusy(false));
  };
  return (
    <div className="scheduled-note" role="group" aria-label={`Scheduled task ${schedule.name}`}>
      <span>
        Scheduled · {schedule.name} ·{" "}
        {schedule.status === "done" ? "done" : schedule.status === "active" ? (schedule.repeats ? "repeats" : "once") : schedule.status}
      </span>
      {controls && open && (
        <>
          <button type="button" disabled={busy} onClick={() => set("done")} title="Mark it done. It will not run again.">
            Done
          </button>
          <button type="button" disabled={busy} onClick={() => set(schedule.status === "active" ? "paused" : "active")}>
            {schedule.status === "active" ? "Pause" : "Resume"}
          </button>
        </>
      )}
      {error && <span role="alert">{error}</span>}
    </div>
  );
}
