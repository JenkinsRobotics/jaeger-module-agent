/** Shared catalog and activation for the library and Character page. */
import { useCallback, useEffect, useState } from "react";
import { call, said } from "./api";
import { settings } from "./avatar";
import { packs, shelve, type Pack } from "./packs";
import { looks, type Look } from "./players";

export const CHARACTER_PACK = "avatar-character-pack";
export const rememberedCharacter = () =>
  localStorage.getItem(CHARACTER_PACK) || "";
export const rememberCharacter = (pack: string) =>
  localStorage.setItem(CHARACTER_PACK, pack);

export function usePackLibrary() {
  const [rows, setRows] = useState<Pack[]>([]),
    [appearances, setLooks] = useState<Look[]>([]);
  const [worn, setWorn] = useState(""),
    [note, setNote] = useState(""),
    [changing, setChanging] = useState(false),
    [loading, setLoading] = useState(true);
  const refresh = useCallback(async () => {
    const results = await Promise.allSettled([packs(), looks(), settings()]);
    const [catalog, rendered, config] = results;
    if (catalog.status === "fulfilled") setRows(catalog.value);
    if (rendered.status === "fulfilled") setLooks(rendered.value);
    if (config.status === "fulfilled")
      setWorn(
        config.value.active_avatar ?? config.value.settings.player.avatar ?? "",
      );
    const errors = results.filter((r) => r.status === "rejected");
    if (errors.length) setNote(errors.map((r) => said(r.reason)).join(" · "));
    setLoading(false);
  }, []);
  useEffect(() => {
    void refresh();
  }, [refresh]);
  const activate = async (look: Look) => {
    setChanging(true);
    setNote("Activating avatar…");
    try {
      await call(`packs/${look.pack}/activate`, { look: look.key });
      const name = `${look.pack}/${look.key}`;
      setWorn(name);
      setNote(`${name} is active and saved for the next launch.`);
    } catch (e) {
      setNote(said(e));
    } finally {
      setChanging(false);
    }
  };
  return {
    shelf: shelve(rows, appearances),
    worn,
    note,
    changing,
    loading,
    refresh,
    activate,
  };
}
