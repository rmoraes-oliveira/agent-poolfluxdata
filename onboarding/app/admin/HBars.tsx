// Barras horizontais (ranking/funil simples) em HTML: uma cor, rótulo à esquerda, valor à direita.
export type HBarItem = { k: string; n: number; extra?: string };

export default function HBars({ items, max, empty = "Sem dados ainda." }: { items: HBarItem[]; max?: number; empty?: string }) {
  const top = max ?? Math.max(1, ...items.map((i) => i.n));
  return (
    <div className="hbars">
      {items.map((i) => (
        <div key={i.k} className="hrow">
          <span className="hl">{i.k}</span>
          <span className="meter"><span style={{ width: `${Math.min(100, (i.n / top) * 100)}%` }} /></span>
          <span className="hv">{i.n}{i.extra ? ` · ${i.extra}` : ""}</span>
        </div>
      ))}
      {items.length === 0 && <span className="muted">{empty}</span>}
    </div>
  );
}
