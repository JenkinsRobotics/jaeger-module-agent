// The library as a gallery: one card per pack, its picture first.
import { cardUrl, type Shelf } from "../../packs.ts";

export function PackGallery({
  packs,
  chosen,
  worn,
  onChoose,
  onOpen,
}: {
  packs: Shelf[];
  chosen: string;
  worn: string;
  onChoose: (pack: string) => void;
  onOpen: (pack: string) => void;
}) {
  return (
    <div className="pack-gallery">
      {packs.map((p) => (
        <article
          key={p.pack}
          className="pack-card"
          data-selected={chosen === p.pack}
        >
          <button
            className="pack-card-select"
            aria-pressed={chosen === p.pack}
            onClick={() => onChoose(p.pack)}
          >
            <span className="pack-art">
              {p.card ? (
                <img src={cardUrl(p)} alt="" loading="lazy" />
              ) : (
                <span>{p.name.slice(0, 1)}</span>
              )}
              {worn.split("/")[0] === p.pack ? <em>Active</em> : null}
            </span>
            <b>{p.name}</b>
            <small>
              {p.version ? `v${p.version} · ` : ""}
              {p.looks.length} {p.looks.length === 1 ? "look" : "looks"}
            </small>
          </button>
          <button className="pack-card-open" onClick={() => onOpen(p.pack)}>
            Open character
          </button>
        </article>
      ))}
    </div>
  );
}
