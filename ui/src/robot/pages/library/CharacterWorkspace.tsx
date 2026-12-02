import { useState } from "react";
import { useCharacterDocument } from "./useCharacterDocument";
import { cardUrl, fileUrl, type Shelf } from "../../packs";
import type { Look } from "../../players";
import { PackFiles } from "../demo/PackFiles";
import { CharacterFields, Traits } from "./CharacterFields";
import { CharacterLooks } from "./CharacterLooks";
import { PackParameters } from "./PackParameters";
import { applyPersona, checkDocument } from "./character";
import "./character.css";

const TABS = [
  "Overview",
  "Character",
  "Traits",
  "Looks & controls",
  "Assets",
  "Pack settings",
] as const;

export function CharacterWorkspace({
  pack,
  worn,
  changing,
  activationNote,
  activate,
  close,
  refresh,
}: {
  pack: Shelf;
  worn: string;
  changing: boolean;
  activationNote: string;
  activate: (l: Look) => void;
  close: () => void;
  refresh: () => void;
}) {
  const {
    loaded,
    draft,
    setDraft,
    profile,
    setProfile,
    look,
    setLook,
    message,
    setMessage,
    error,
    busy,
    dirty,
    reload,
    save,
    run,
    discard,
  } = useCharacterDocument(pack.pack, refresh);
  const [tab, setTab] = useState<(typeof TABS)[number]>("Overview"),
    [voice, setVoice] = useState(false);
  const sheet = draft?.profiles[profile]?.character;
  const selectedLook = pack.looks.find((l) => l.key === look);
  return (
    <div className="character-workspace">
      <header>
        <button
          onClick={() => {
            if (
              !dirty ||
              window.confirm("Discard unsaved character changes?")
            ) {
              discard();
              close();
            }
          }}
        >
          ‹ Avatar library
        </button>
        <span />
        {dirty && <small>Unsaved changes</small>}
        <button
          disabled={busy}
          onClick={() => {
            if (
              !dirty ||
              window.confirm("Discard changes and reload this pack?")
            )
              void reload();
          }}
        >
          Reload
        </button>
        <button className="primary" disabled={!dirty || busy} onClick={save}>
          {busy ? "Working…" : "Save changes"}
        </button>
      </header>
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
      {activationNote && <p role="status">{activationNote}</p>}
      {!draft ? (
        <p>{error ? "The pack could not be opened." : "Loading character…"}</p>
      ) : (
        <>
          <div className="character-heading">
            {(pack.card || draft.profiles[profile]?.card) && (
              <img
                src={
                  draft.profiles[profile]?.card
                    ? fileUrl(pack.pack, draft.profiles[profile].card!)
                    : cardUrl(pack)
                }
                alt=""
              />
            )}
            <div>
              <h1>{draft.name}</h1>
              <p>
                {draft.description || sheet?.identity?.role || "Avatar pack"}
              </p>
              <small>
                {draft.version} · {Object.keys(draft.profiles).length} profiles
                · {pack.looks.length} appearances
                {worn.split("/")[0] === pack.pack ? " · Active avatar" : ""}
              </small>
            </div>
            <button
              disabled={!selectedLook?.body || changing || busy}
              onClick={() => selectedLook && activate(selectedLook)}
            >
              {worn === `${pack.pack}/${look}`
                ? "Reload active avatar"
                : "Activate avatar"}
            </button>
          </div>
          <nav
            className="character-tabs"
            aria-label="Character panels"
            role="tablist"
          >
            {TABS.map((t) => (
              <button
                key={t}
                role="tab"
                aria-selected={t === tab}
                onClick={() => setTab(t)}
              >
                {t}
              </button>
            ))}
          </nav>
          <div className="character-content" role="tabpanel" aria-label={tab}>
            {["Overview", "Character", "Traits"].includes(tab) && (
              <label className="character-profile">
                Character profile{" "}
                <select
                  aria-label="Character profile"
                  value={profile}
                  onChange={(e) => setProfile(e.target.value)}
                  disabled={!Object.keys(draft.profiles).length}
                >
                  {Object.keys(draft.profiles).map((p) => (
                    <option key={p}>{p}</option>
                  ))}
                </select>
              </label>
            )}
            {tab === "Overview" && (
              <>
                <p>
                  {sheet?.description ||
                    sheet?.identity?.role ||
                    "This pack supplies visual appearances without a character profile."}
                </p>
                <dl className="character-facts">
                  <dt>Preferred voice</dt>
                  <dd>{sheet?.identity?.voice_id || "Not specified"}</dd>
                  <dt>Voice tone</dt>
                  <dd>{sheet?.identity?.voice_tone || "Not specified"}</dd>
                  <dt>Author</dt>
                  <dd>{sheet?.author || pack.author || "Not specified"}</dd>
                  <dt>License</dt>
                  <dd>{sheet?.license || pack.license || "Not specified"}</dd>
                  <dt>Default appearance</dt>
                  <dd>{draft.default_representation || "None"}</dd>
                </dl>
                {sheet && <Traits sheet={sheet} />}
                <p className="character-hint">
                  Traits describe this character; they are not measured
                  abilities or hardware capabilities.
                </p>
              </>
            )}
            {tab === "Character" &&
              (sheet ? (
                <>
                  <CharacterFields
                    sheet={sheet}
                    change={(character) =>
                      setDraft({
                        ...draft,
                        profiles: {
                          ...draft.profiles,
                          [profile]: { ...draft.profiles[profile], character },
                        },
                      })
                    }
                  />
                  <section className="character-apply">
                    <h3>Use this character in chat</h3>
                    <p>
                      Applies the saved profile as the agent’s standing
                      instructions. Existing standing instructions are replaced;
                      conversation history, tools and permissions are retained.
                    </p>
                    <label>
                      <input
                        type="checkbox"
                        checked={voice}
                        onChange={(e) => setVoice(e.target.checked)}
                        disabled={!sheet.identity?.voice_id}
                      />{" "}
                      Use preferred voice too
                    </label>
                    <button
                      disabled={!loaded?.chat_supported || dirty || busy}
                      onClick={() =>
                        run(async () => {
                          await applyPersona(
                            pack.pack,
                            profile,
                            loaded!.revision,
                            voice,
                          );
                          setMessage(
                            "Saved persona applied. The agent is preparing with the same conversation.",
                          );
                        })
                      }
                    >
                      Use saved persona in chat
                    </button>
                    {!loaded?.chat_supported && (
                      <p>This host manages the live persona separately.</p>
                    )}
                    {dirty && <p>Save your changes before applying.</p>}
                  </section>
                </>
              ) : (
                <p>
                  This pack has no character profile. Add one in Pack settings.
                </p>
              ))}
            {tab === "Traits" &&
              (sheet ? (
                <Traits
                  sheet={sheet}
                  change={(character) =>
                    setDraft({
                      ...draft,
                      profiles: {
                        ...draft.profiles,
                        [profile]: { ...draft.profiles[profile], character },
                      },
                    })
                  }
                />
              ) : (
                <p>No character profile.</p>
              ))}
            {tab === "Looks & controls" && (
              <CharacterLooks
                pack={pack}
                selected={look}
                choose={setLook}
                worn={worn}
                changing={changing}
                activate={activate}
              />
            )}
            {tab === "Assets" && <PackFiles pack={pack.pack} />}
            {tab === "Pack settings" && (
              <PackParameters
                data={draft}
                change={setDraft}
                validate={async (candidate) =>
                  (await checkDocument(pack.pack, candidate, loaded!.revision))
                    .document
                }
              />
            )}
          </div>
        </>
      )}
    </div>
  );
}
