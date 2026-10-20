// Gráfico de colunas em SVG puro (renderiza no servidor, sem biblioteca). Uma série só: cor única, grade
// discreta, rótulo apenas no pico e tooltip nativo (<title>) em cada coluna. A tabela de valores fica em
// <details> para quem não enxerga a cor ou prefere números.

type Point = { label: string; value: number };

const W = 600, H = 150, PAD = { l: 34, r: 6, t: 14, b: 22 };

function niceMax(v: number): number {
  if (v <= 0) return 1;
  const pow = 10 ** Math.floor(Math.log10(v));
  const n = v / pow;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * pow;
}

export default function ColumnChart({ title, data, format }: { title: string; data: Point[]; format: (n: number) => string }) {
  const max = niceMax(Math.max(0, ...data.map((d) => d.value)));
  const iw = W - PAD.l - PAD.r, ih = H - PAD.t - PAD.b;
  const slot = data.length ? iw / data.length : iw;
  const bw = Math.max(2, Math.min(18, slot - 2));
  const y = (v: number) => PAD.t + ih - (v / max) * ih;
  const peak = data.reduce((best, d, i) => (d.value > (data[best]?.value ?? -1) ? i : best), 0);
  const ticks = [0, max / 2, max];
  const every = Math.max(1, Math.ceil(data.length / 8));
  const total = data.reduce((a, d) => a + d.value, 0);

  return (
    <figure className="chart">
      <figcaption><span>{title}</span><strong>{format(total)}</strong></figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${title}: total ${format(total)} no período`}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(t)} y2={y(t)} className={t === 0 ? "axis" : "grid"} />
            <text x={PAD.l - 6} y={y(t) + 4} textAnchor="end" className="tick">{format(t)}</text>
          </g>
        ))}
        {data.map((d, i) => {
          const x = PAD.l + i * slot + (slot - bw) / 2;
          const h = Math.max(d.value > 0 ? 2 : 0, (d.value / max) * ih);
          return (
            <g key={d.label}>
              <rect x={PAD.l + i * slot} y={PAD.t} width={slot} height={ih} fill="transparent"><title>{`${d.label}: ${format(d.value)}`}</title></rect>
              <path className="col" d={`M${x},${PAD.t + ih} v${-Math.max(0, h - 3)} q0,-3 3,-3 h${bw - 6} q3,0 3,3 v${Math.max(0, h - 3)} z`} />
              {i % every === 0 && <text x={x + bw / 2} y={H - 6} textAnchor="middle" className="tick">{d.label}</text>}
            </g>
          );
        })}
        {data[peak]?.value > 0 && (
          <text x={Math.min(W - PAD.r - 14, Math.max(PAD.l + 14, PAD.l + peak * slot + slot / 2))} y={y(data[peak].value) - 4} textAnchor="middle" className="peak">
            {format(data[peak].value)}
          </text>
        )}
      </svg>
      <details>
        <summary>Ver como tabela</summary>
        <table><tbody>{data.map((d) => <tr key={d.label}><td>{d.label}</td><td className="n">{format(d.value)}</td></tr>)}</tbody></table>
      </details>
    </figure>
  );
}
