// Avatar library: every shipped pack as a gallery or a list. The Details panel beside it shows the chosen pack, where
// a look can be opened in a virtual player or worn as the avatar.
import { call } from "../../api";
import { useEffect, useState } from "react";
import { settings as loadSettings } from "../../avatar.ts";
import { looks as loadLooks, type Look } from "../../players.ts";
import {
  arrange,
  DEMO_LOOK,
  packs as loadPacks,
  shelve,
  type Kind,
  type Pack,
  type Sort,
} from "../../packs.ts";
import { Icon } from "../../../app-shell/AppShell";
import { BarMenu } from "./BarMenu.tsx";
import { CharacterWorkspace } from "./CharacterWorkspace";
import { PackDetails } from "./PackDetails.tsx";
import { PackGallery } from "./PackGallery.tsx";
import { PackList } from "./PackList.tsx";
import "./library.css";

const KINDS: [Kind, string][] = [
  ["all", "All"],
  ["3d", "3D"],
  ["2d", "2D"],
  ["led", "LED"],
];
const SORTS: [Sort["by"], string][] = [
  ["name", "Name"],
  ["version", "Version"],
  ["looks", "Looks"],
];
type View = "gallery" | "list";

export function Library({ onOpened }: { onOpened: () => void }) {
  const [looks, setLooks] = useState<Look[]>([]),
    [rows, setRows] = useState<Pack[]>([]),
    [note, setNote] = useState(""),
    [worn, setWorn] = useState("");
  const [find, setFind] = useState(""),
    [kind, setKind] = useState<Kind>("all"),
    [sort, setSort] = useState<Sort>({ by: "name", down: false });
  const [view, setView] = useState<View>(() =>
    localStorage.getItem("library-view") === "list" ? "list" : "gallery",
  );
  const [details, setDetails] = useState(
    () => localStorage.getItem("library-details") !== "0",
  );
  const [workspace, setWorkspace] = useState("");
  const [chosen, setChosen] = useState(""),
    [changing, setChanging] = useState(false);
  useEffect(() => {
    loadLooks().then(setLooks, (e) => setNote(String(e.message)));
    loadPacks().then(setRows, () => undefined); // without it the packs still list, by folder name
    loadSettings().then(
      (r) => setWorn(r.active_avatar ?? r.settings.player.avatar ?? ""),
      () => undefined,
    );
  }, []);
  const shelf = shelve(rows, looks),
    shown = arrange(shelf, find, kind, sort),
    open = shelf.find((p) => p.pack === chosen);
  const refresh = () => {
    void loadPacks().then(setRows, (e) => setNote(e.message));
    void loadLooks().then(setLooks, (e) => setNote(e.message));
  };
  const choose = (pack: string) => {
    setChosen(pack);
    setDetails(true);
  };
  const activePack = shelf.find((p) => p.pack === workspace);
  const show = (v: View) => {
    setView(v);
    localStorage.setItem("library-view", v);
  };
  const play = (l: Look) => {
    sessionStorage.setItem(DEMO_LOOK, `${l.pack}/${l.key}`);
    onOpened();
  };
  const wear = async (l: Look) => {
    setChanging(true);
    setNote("Activating avatar…");
    try {
      const name = `${l.pack}/${l.key}`,
        reply = await call<{ error?: string }>(`packs/${l.pack}/activate`, {
          look: l.key,
        });
      if (reply.error) return setNote(reply.error);
      setWorn(name);
      setNote(`${name} is active and saved for the next launch.`);
    } catch (e) {
      setNote(e instanceof Error ? e.message : String(e));
    } finally {
      setChanging(false);
    }
  };
  if (activePack)
    return (
      <CharacterWorkspace
        key={workspace}
        pack={activePack}
        worn={worn}
        changing={changing}
        activationNote={note}
        activate={wear}
        close={() => setWorkspace("")}
        refresh={refresh}
      />
    );
  return (
    <div className="library">
      <div className="library-bar">
        <div className="chips" role="group" aria-label="Kind of look">
          {KINDS.map(([k, label]) => (
            <button
              key={k}
              aria-pressed={kind === k}
              onClick={() => setKind(k)}
            >
              {label}
            </button>
          ))}
        </div>
        <input
          type="search"
          placeholder="Filter by name or author"
          value={find}
          onChange={(e) => setFind(e.target.value)}
          aria-label="Filter packs"
        />
        <span className="library-tools">
          <span className="library-count">
            {shown.length} of {shelf.length} packs
          </span>
          <BarMenu
            label="Sort"
            icon="layers"
            text="Sort"
            value={sort.by}
            options={SORTS.map(([id, label]) => ({ id, label }))}
            onChoose={(by) => setSort({ by, down: false })}
          />
          <BarMenu
            label="View"
            icon={view === "list" ? "list" : "dashboard"}
            value={view}
            onChoose={show}
            options={[
              { id: "gallery", label: "Gallery view", icon: "dashboard" },
              { id: "list", label: "List view", icon: "list" },
            ]}
          />
          <button
            className="bar-button"
            aria-pressed={details}
            onClick={() => {
              setDetails(!details);
              localStorage.setItem("library-details", details ? "0" : "1");
            }}
          >
            <Icon name="sidebar-right" />
            <span>Details</span>
          </button>
        </span>
      </div>
      {note ? (
        <p className="note" role="status">
          {note}
        </p>
      ) : null}
      <div className="library-body">
        <div className="library-main">
          {view === "gallery" ? (
            <PackGallery
              packs={shown}
              chosen={chosen}
              worn={worn}
              onChoose={choose}
              onOpen={setWorkspace}
            />
          ) : (
            <PackList
              packs={shown}
              chosen={chosen}
              worn={worn}
              sort={sort}
              onSort={setSort}
              onChoose={choose}
              onOpen={setWorkspace}
            />
          )}
          {looks.length && !shown.length ? (
            <p className="library-none">No pack matches.</p>
          ) : null}
        </div>
        {details ? (
          <aside className="pack-details" aria-label="Details">
            {open ? (
              <PackDetails
                pack={open}
                worn={worn}
                changing={changing}
                onPlay={play}
                onWear={wear}
                onOpen={() => setWorkspace(open.pack)}
              />
            ) : (
              <p className="pack-nothing">
                <Icon name="character" />
                Select a pack to see its details.
              </p>
            )}
          </aside>
        ) : null}
      </div>
    </div>
  );
}
