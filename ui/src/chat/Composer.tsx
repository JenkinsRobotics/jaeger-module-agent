import { useRef, useState } from "react";
import { api } from "../api";
import { ChatControls, type ChatMenu } from "../ChatControls";
import { VoiceButtons } from "../VoiceButtons";
import type { Settings, State } from "../types";
import { parseCommand } from "../commands/catalog";
import { useCommandCompletion } from "../commands/Completion";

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
  commandBusy,
  busyMode,
  recall,
  connectedBody = false,
  suggestion = "",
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
  commandBusy: boolean;
  busyMode: "queue" | "steer";
  recall: (direction: -1 | 1, draft: string) => string;
  connectedBody?: boolean;
  suggestion?: string;
}) {
  const working = state.status === "working";
  const input = useRef<HTMLTextAreaElement>(null);
  const offered = !draft && !editing ? suggestion : "";   // fills the box; never sends
  const command = !connectedBody && !!parseCommand(draft);
  const completion = useCommandCompletion(draft, setDraft, !connectedBody);
  // File reads and dictation finish asynchronously while the user can type.
  const latestDraft = useRef(draft);
  latestDraft.current = draft;
  // A pasted or dropped picture rides with the next message, typed or spoken.
  const [picture, setPicture] = useState("");
  const attachPicture = (files: FileList | null | undefined) => {
    const file = [...(files ?? [])].find((f) => f.type.startsWith("image/"));
    if (!file) return false;
    void createImageBitmap(file).then((bitmap) => {
      const scale = Math.min(1, 896 / Math.max(bitmap.width, bitmap.height));
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(bitmap.width * scale);
      canvas.height = Math.round(bitmap.height * scale);
      canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      const image = canvas.toDataURL("image/jpeg", 0.9);
      return api("/api/chat/image", { image }).then(() => setPicture(image));
    }).catch((error) => onError(String(error)));
    return true;
  };
  const removePicture = () => { setPicture(""); void api("/api/chat/image", { image: "" }).catch(() => {}); };
  const sendAll = (steer?: boolean) => { send(steer); setPicture(""); };
  return (
    <form
      className="composer"
      onSubmit={(e) => {
        e.preventDefault();
        sendAll();
      }}
      onPaste={(e) => { if (attachPicture(e.clipboardData?.files)) e.preventDefault(); }}
      onDragOver={(e) => { if ([...e.dataTransfer.types].includes("Files")) e.preventDefault(); }}
      onDrop={(e) => { if (attachPicture(e.dataTransfer.files)) e.preventDefault(); }}
    >
      {completion.menu}
      {editing && (
        <div className="chat-edit-note">
          Editing a previous message · sends as a new turn
          <button type="button" onClick={cancelEdit}>
            Cancel
          </button>
        </div>
      )}
      {picture && (
        <div className="chat-edit-note">
          <img src={picture} alt="Picture for the next message" style={{ height: 48, borderRadius: 6 }} />
          Goes with your next message, typed or spoken
          <button type="button" onClick={removePicture}>
            Remove
          </button>
        </div>
      )}
      {offered && (
        <button
          type="button"
          className="composer-suggestion"
          aria-label={`Use suggestion: ${offered}`}
          title="Click, or press Tab in the empty message box, to use this suggestion"
          onClick={() => { setDraft(offered); input.current?.focus(); }}
        >
          <span>{offered}</span>
          <kbd>Tab</kbd>
        </button>
      )}
      <textarea
        ref={input}
        {...completion.inputProps}
        rows={2}
        maxLength={connectedBody ? 4000 : 16000}
        aria-label="Message the agent"
        placeholder={
          working && !connectedBody
            ? "Add a follow-up, or steer this task…"
            : `Message ${state.robot_name || "Jaeger"}…`
        }
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Tab" && !e.shiftKey && offered) {
            e.preventDefault();
            setDraft(offered);
            return;
          }
          if (
            e.altKey &&
            ["ArrowUp", "ArrowDown"].includes(e.key) &&
            !e.nativeEvent.isComposing
          ) {
            e.preventDefault();
            setDraft(recall(e.key === "ArrowUp" ? -1 : 1, draft));
            return;
          }
          if (completion.key(e)) return;
          if (
            e.key === "Enter" &&
            !e.shiftKey &&
            !e.nativeEvent.isComposing &&
            (settings?.app?.send_with_enter !== false || e.metaKey || e.ctrlKey)
          ) {
            e.preventDefault();
            sendAll();
          }
        }}
      />
      {!command && !!draft.trim() && !["ready", "working"].includes(state.status) && (
        <div className="composer-command-hint" role="status">
          {state.status === "starting" || state.status === "switching"
            ? "The agent is getting ready. Send as soon as it is."
            : "The agent is not running, so this cannot be sent yet. Start it from the menu."}
        </div>
      )}
      {command && (
        <div className="composer-command-hint">
          Commands run locally · /help lists commands · // sends a literal slash
        </div>
      )}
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
              setDraft(
                latestDraft.current
                  ? `${latestDraft.current.trimEnd()} ${text}`
                  : text,
              )
            }
            onSaved={onSaved}
          />
        )}
        {draft.trim() && (
          <>
            {working && !command && !connectedBody && (
              <button
                type="button"
                className="composer-steer"
                disabled={sending}
                onClick={() => sendAll(true)}
                title="Apply at the next model step, or queue if the turn has finished"
              >
                Steer
              </button>
            )}
            <button
              className="composer-send"
              aria-label={
                command
                  ? "Run command"
                  : working && !connectedBody
                    ? busyMode === "steer"
                      ? "Steer message"
                      : "Queue message"
                    : "Send message"
              }
              title={
                command
                  ? "Run command"
                  : working && !connectedBody
                    ? `${busyMode === "steer" ? "Steer this task" : "Queue as a follow-up"} · /busy changes this`
                    : connectedBody
                      ? "Send message"
                      : "Send message · / for commands"
              }
              disabled={
                sending ||
                (connectedBody && working) ||
                commandBusy ||
                (!command && !["ready", "working"].includes(state.status))
              }
            >
              {command ? "↵" : working ? "+" : "↑"}
            </button>
          </>
        )}
      </div>
    </form>
  );
}
