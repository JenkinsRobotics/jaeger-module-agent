import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ScheduledNote, newestScheduled } from "./ScheduledNote";
import { api } from "../api";
import type { Turn } from "../types";
vi.mock("../api", () => ({ api: vi.fn(async () => ({ ok: true })) }));
afterEach(() => { cleanup(); vi.clearAllMocks(); });

const turn = (id: number, status = "active"): Turn => ({ id, user: "[Scheduled: logs] Check", answer: "ok", outcome: "completed", schedule: { name: "logs", status, repeats: true } });

it("offers Done on the newest scheduled message and marks the schedule done", async () => {
  const history = [turn(1), { id: 2, user: "hi", answer: "hello", outcome: "completed" }, turn(3)];
  expect([...newestScheduled(history)]).toEqual([3]);
  const changed = vi.fn();
  render(<ScheduledNote turn={history[2]} controls onChanged={changed} />);
  fireEvent.click(screen.getByRole("button", { name: "Done" }));
  await waitFor(() => expect(changed).toHaveBeenCalled());
  expect(api).toHaveBeenCalledWith("/api/schedules/state", { name: "logs", status: "done" });
});

it("shows no controls once the schedule is done, or on a message nobody scheduled", () => {
  const { container } = render(<ScheduledNote turn={turn(1, "done")} controls onChanged={() => {}} />);
  expect(screen.queryByRole("button")).toBeNull();
  expect(container.textContent).toContain("done");
  cleanup();
  expect(render(<ScheduledNote turn={{ id: 2, user: "hi", answer: "", outcome: "completed" }} controls onChanged={() => {}} />).container.innerHTML).toBe("");
});
