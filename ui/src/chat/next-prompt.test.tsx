import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { Composer } from "./Composer";
import { useNextPrompt } from "./useNextPrompt";
import { api } from "../api";
import type { State } from "../types";
vi.mock("../api", () => ({ api: vi.fn() }));
afterEach(() => { cleanup(); vi.clearAllMocks(); });

const state = { ready: true, status: "ready", model: "", provider: "", queued: 0, voice: false, robot_name: "Jaeger" } as State;
const composer = (draft: string, setDraft = vi.fn(), send = vi.fn()) => {
  render(<Composer draft={draft} setDraft={setDraft} editing={false} cancelEdit={() => {}} state={state} settings={null}
    menu="" setMenu={() => {}} busy={false} sending={false} send={send} stop={() => {}} onSaved={() => {}} onPage={() => {}}
    onError={() => {}} commandBusy={false} busyMode="queue" recall={() => ""} suggestion="Show me the diff" />);
  return { setDraft, send };
};

it("asks for a suggestion once the reply is done and stays silent when off or failing", async () => {
  vi.mocked(api).mockResolvedValue({ suggestion: " Show me the diff " });
  const { result, rerender } = renderHook(({ ready, enabled }) => useNextPrompt("s1", "Done.", ready, enabled), { initialProps: { ready: false, enabled: true } });
  await new Promise(r => setTimeout(r, 800));
  expect(api).not.toHaveBeenCalled();
  rerender({ ready: true, enabled: true });
  await waitFor(() => expect(result.current).toBe("Show me the diff"), { timeout: 2000 });
  expect(api).toHaveBeenCalledWith("/api/chat/suggest", { reply: "Done." });
  rerender({ ready: true, enabled: false });
  expect(result.current).toBe("");
  cleanup(); vi.clearAllMocks();
  vi.mocked(api).mockRejectedValue(new Error("offline"));
  const failed = renderHook(() => useNextPrompt("s1", "Done.", true, true));
  await waitFor(() => expect(api).toHaveBeenCalled(), { timeout: 2000 });
  expect(failed.result.current).toBe("");
});

it("fills the empty composer from the chip or Tab without sending", () => {
  const { setDraft, send } = composer("");
  fireEvent.click(screen.getByRole("button", { name: "Use suggestion: Show me the diff" }));
  fireEvent.keyDown(screen.getByLabelText("Message the agent"), { key: "Tab" });
  expect(setDraft.mock.calls).toEqual([["Show me the diff"], ["Show me the diff"]]);
  expect(send).not.toHaveBeenCalled();
});

it("leaves Tab and the composer alone once something is typed", () => {
  const { setDraft } = composer("hello");
  expect(screen.queryByRole("button", { name: /Use suggestion/ })).toBeNull();
  expect(fireEvent.keyDown(screen.getByLabelText("Message the agent"), { key: "Tab" })).toBe(true);
  expect(setDraft).not.toHaveBeenCalled();
});
