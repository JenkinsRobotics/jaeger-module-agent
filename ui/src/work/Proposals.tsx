import { useState } from "react";
import { api } from "../api";
import { ReplyMarkdown } from "../ReplyMarkdown";
import { TaskReceipt } from "./TaskReceipt";
import { type Work, type BoardData, type Act, running } from "./types";
export function Proposals({
  work,
  data,
  busy,
  act,
  refresh,
}: {
  work: Work;
  data: BoardData;
  busy: boolean;
  act: Act;
  refresh: () => Promise<void>;
}) {
  const [title, setTitle] = useState(""),
    [filter, setFilter] = useState("open");
  const proposals = data.cards.filter((c) => c.source === "deepthink");
  const change = (id: string, action: string) =>
    void act(async () => {
      await api("/api/work/proposals", { id, action });
      await refresh();
    });
  return (
    <section className="work-section">
      <h3>Deep Think proposals</h3>
      <p className="workspace-note">
        The existing skill-development queue, including agent-proposed work.
        Approval makes a task available to assign to the primary agent. It does
        not start an automatic training run or switch models.
      </p>
      <form
        className="workspace-actions"
        onSubmit={(e) => {
          e.preventDefault();
          void act(async () => {
            await api("/api/work/proposals", { action: "add", title });
            setTitle("");
            await refresh();
          });
        }}
      >
        <input
          aria-label="New proposal"
          required
          maxLength={200}
          placeholder="A skill or improvement to review…"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
        <button disabled={busy || !title.trim()}>Add proposal</button>
      </form>
      <div className="workspace-actions">
        <h3>
          {proposals.filter((c) => c.column === "backlog").length} awaiting
          approval
        </h3>
        <select
          aria-label="Filter proposals"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        >
          <option value="open">Open</option>
          <option value="all">All proposals</option>
          <option value="done">Reviewed</option>
        </select>
      </div>
      {proposals
        .filter(
          (c) =>
            filter === "all" ||
            (filter === "open" ? c.column !== "done" : c.column === "done"),
        )
        .map((card) => {
          const task = work.tasks.find((t) => t.id === card.request_id),
            active = !!task && running(task);
          return (
            <article className="proposal-card" key={card.id}>
              <header>
                <h3>{card.title}</h3>
                <span className="work-status">
                  {card.tags.includes("rejected")
                    ? "Rejected"
                    : active
                      ? "Working"
                      : card.review_required
                        ? "Review result"
                        : card.column === "backlog"
                          ? "Awaiting approval"
                          : card.column === "ready"
                            ? "Approved"
                            : card.column === "done"
                              ? "Reviewed"
                              : card.column}
                </span>
              </header>
              <small>
                Proposed by {card.created_by} · {card.attempts} assigned runs
              </small>
              {card.description && (
                <p className="work-prompt">{card.description}</p>
              )}
              <div className="workspace-actions">
                {["backlog", "blocked"].includes(card.column) && (
                  <button
                    disabled={busy || active}
                    onClick={() => change(card.id, "approve")}
                  >
                    {card.review_required
                      ? "Approve another step"
                      : "Approve proposal"}
                  </button>
                )}
                {card.column === "ready" && (
                  <button
                    disabled={
                      busy || !["ready", "working"].includes(work.state.status)
                    }
                    onClick={() =>
                      void act(async () => {
                        await api("/api/work/cards/run", {
                          id: card.id,
                          session: work.state.session,
                        });
                        await refresh();
                      })
                    }
                  >
                    Assign approved task
                  </button>
                )}
                {card.review_required && (
                  <button
                    disabled={busy || active}
                    onClick={() => change(card.id, "complete")}
                  >
                    Mark reviewed
                  </button>
                )}
                {!active && card.column !== "done" && (
                  <button
                    disabled={busy}
                    onClick={() => change(card.id, "reject")}
                  >
                    Reject proposal
                  </button>
                )}
              </div>
              {task ? (
                <TaskReceipt {...{ task, work, busy, act, refresh }} />
              ) : (
                card.result && (
                  <ReplyMarkdown text={card.result} streaming={false} />
                )
              )}
            </article>
          );
        })}
      {!proposals.length && (
        <div className="space-empty">
          <h3>No improvement proposals yet</h3>
          <p>
            Add an idea here or ask the agent to propose a Deep Think task. Its
            proposal will wait for your review.
          </p>
        </div>
      )}
      <p className="workspace-note">
        Automatic skill training, benchmark promotion and rollback are not
        connected to the desktop runtime yet. This view exposes the saved queue
        and manual work without claiming those integrations are finished.
      </p>
    </section>
  );
}
