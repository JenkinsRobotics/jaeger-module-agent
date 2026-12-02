import { useRef } from "react";
import { ChatControls, type ChatMenu } from "../ChatControls";
import { VoiceButtons } from "../VoiceButtons";
import type { Settings, State } from "../types";

export function Composer({
  draft,
  setDraft,
  editing,
  cancelEdit,
  state,
  settings,
  menu,
  setMenu,
  busy,
  sending,
  send,
  stop,
  onSaved,
  onPage,
  onError,
}: {
  draft: string;
  setDraft: (text: string) => void;
  editing: boolean;
  cancelEdit: () => void;
  state: State;
  settings: Settings | null;
  menu: ChatMenu;
  setMenu: (menu: ChatMenu) => void;
  busy: boolean;
  sending: boolean;
  send: (steer?: boolean) => void;
  stop: () => void;
  onSaved: (settings: Settings, state: State) => void;
  onPage: (id: string) => void;
  onError: (error: string) => void;
}) {
  const working = state.status === "working";
  // File reads and dictation finish asynchronously while the user can type.
  const latestDraft = useRef(draft);
  latestDraft.current = draft;
  return (
    <form
      className="composer"
      onSubmit={(e) => {
        e.preventDefault();
        send();
      }}
    >
      {editing && (
        <div className="chat-edit-note">
          Editing a previous message · sends as a new turn
          <button type="button" onClick={cancelEdit}>
            Cancel
          </button>
        </div>
      )}
      <textarea
        rows={2}
        maxLength={16000}
        aria-label="Message the agent"
        placeholder={
          working
            ? "Add a follow-up, or steer this task…"
            : `Message ${state.robot_name || "Jaeger"}…`
        }
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (
            e.key === "Enter" &&
            !e.shiftKey &&
            !e.nativeEvent.isComposing &&
            (settings?.app?.send_with_enter !== false || e.metaKey || e.ctrlKey)
          ) {
            e.preventDefault();
            send();
          }
        }}
      />
      <div className="composer-footer">
        {settings && (
          <ChatControls
            settings={settings}
            state={state}
            menu={menu}
            onMenu={setMenu}
            onSaved={onSaved}
            attachmentBudget={16000 - draft.length}
            onAttach={(text) => setDraft(latestDraft.current + text)}
            onPage={onPage}
          />
        )}
        {working && (
          <button
            type="button"
            className="composer-icon"
            aria-label="Stop agent"
            title="Stop agent and queued work"
            onClick={stop}
          >
            ■
          </button>
        )}
        {settings && (
          <VoiceButtons
            settings={settings}
            busy={busy}
            onError={onError}
            onText={(text) =>
              setDraft(latestDraft.current ? `${latestDraft.current.trimEnd()} ${text}` : text)
            }
            onSaved={onSaved}
          />
        )}
        {draft.trim() && (
          <>
            {working && (
              <button
                type="button"
                className="composer-steer"
                disabled={sending}
                onClick={() => send(true)}
                title="Apply at the next model step, or queue if the turn has finished"
              >
                Steer
              </button>
            )}
            <button
              className="composer-send"
              aria-label={working ? "Queue message" : "Send message"}
              title={working ? "Queue as a follow-up" : "Send message"}
              disabled={sending || !["ready", "working"].includes(state.status)}
            >
              {working ? "+" : "↑"}
            </button>
          </>
        )}
      </div>
    </form>
  );
}
