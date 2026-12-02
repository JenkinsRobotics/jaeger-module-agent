// Virtual displays: windows onto the avatar the agent wears, kept on this device. Each is a name and a size; they
// all read the avatar's one stream and none of them changes it.
export type VirtualDisplay = { id: string; name: string; size: number };
export const SIZES = [256, 512, 1024];
const KEY = 'virtual-displays';

export function load(): VirtualDisplay[] {
  try {
    const rows = JSON.parse(localStorage.getItem(KEY) ?? '[]');
    return Array.isArray(rows) ? rows.filter(r => r && typeof r.id === 'string' && typeof r.name === 'string' && SIZES.includes(r.size)) : [];
  } catch { return []; }
}
export function save(rows: VirtualDisplay[]): VirtualDisplay[] { localStorage.setItem(KEY, JSON.stringify(rows)); return rows; }
export const added = (rows: VirtualDisplay[], size: number): VirtualDisplay[] => {
  const number = Math.max(0, ...rows.map(r => +(r.name.match(/^Display (\d+)$/)?.[1] ?? 0))) + 1;
  return [...rows, { id: `d${Date.now().toString(36)}`, name: `Display ${number}`, size }];
};
/** The display in a window of its own. */
export const popOut = (d: VirtualDisplay, viewer: string) => window.open(viewer, `jaeger-display-${d.id}`, `popup,width=${Math.min(d.size, 900) + 40},height=${Math.min(d.size, 900) + 80}`);
