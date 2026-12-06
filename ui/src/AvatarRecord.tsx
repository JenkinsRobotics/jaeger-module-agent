/** Record the avatar: her frames (the stream every output reads) into a video file, from a button in the avatar view's floating bar. */
import { useEffect, useRef, useState } from "react";
import { frames } from "./robot/StreamView";

const TYPES = ["video/mp4;codecs=avc1", "video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm"];

export function AvatarRecord({ name }: { name: string }) {
  const [since, setSince] = useState(0), [, tick] = useState(0), [error, setError] = useState("");
  const stop = useRef<AbortController | null>(null);
  useEffect(() => () => stop.current?.abort(), []);
  useEffect(() => { if (!since) return; const t = setInterval(() => tick(n => n + 1), 1000); return () => clearInterval(t); }, [since]);
  const type = typeof MediaRecorder === "undefined" ? undefined : TYPES.find(t => MediaRecorder.isTypeSupported(t));
  const can = !!type && !!HTMLCanvasElement.prototype.captureStream;   // otherwise this browser cannot record a canvas
  const [offered, setOffered] = useState(false);   // only a backend that hands out the avatar's frames has anything to record
  useEffect(() => {
    if (!can) return;
    const ask = new AbortController();
    fetch("/api/avatar/stream", { signal: ask.signal }).then(r => { setOffered(r.ok); ask.abort(); }, () => {});
    return () => ask.abort();
  }, [can, name]);
  if (!can || !offered) return null;
  async function record() {
    const ending = stop.current = new AbortController(), canvas = document.createElement("canvas"), g = canvas.getContext("2d")!;
    let recorder: MediaRecorder | null = null;
    const chunks: Blob[] = [];
    setError(""); setSince(Date.now());
    try {
      for await (const { width, height, bytes } of frames("/api/avatar/stream", ending.signal)) {
        if (canvas.width !== width || canvas.height !== height) { if (recorder) break; canvas.width = width; canvas.height = height; }   // a new size is a new video
        const picture = g.createImageData(width, height), data = picture.data;
        for (let i = 0, j = 0; j < bytes.length; i += 4, j += 3) { data[i] = bytes[j]; data[i + 1] = bytes[j + 1]; data[i + 2] = bytes[j + 2]; data[i + 3] = 255; }
        g.putImageData(picture, 0, 0);
        if (!recorder) {
          recorder = new MediaRecorder(canvas.captureStream(30), { mimeType: type, videoBitsPerSecond: 6_000_000 });
          recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
          recorder.start(1000);
        }
      }
    } catch (e) { if (!ending.signal.aborted) setError((e as Error).message || "The recording stopped."); }
    setSince(0); stop.current = null;
    if (!recorder) return;
    await new Promise(done => { recorder!.onstop = done; recorder!.stop(); });
    if (!chunks.length) return;
    const link = Object.assign(document.createElement("a"), { href: URL.createObjectURL(new Blob(chunks, { type })),
      download: `${name || "avatar"}-${new Date().toISOString().slice(0, 19).replace(/[T:]/g, "-")}.${type!.includes("mp4") ? "mp4" : "webm"}` });
    link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
  }
  const seconds = since ? Math.floor((Date.now() - since) / 1000) : 0;
  return <>
    <button type="button" className="avatar-record" aria-pressed={!!since} aria-label={since ? "Stop recording and save the video" : "Record the avatar"}
      title={error || (since ? "Stop and save the video" : "Record the avatar (video, no sound yet)")} onClick={() => since ? stop.current?.abort() : void record()}>
      <i aria-hidden="true" />{since ? <span>{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}</span> : null}
    </button>
    {error ? <span className="sr-only" role="alert">{error}</span> : null}
  </>;
}
