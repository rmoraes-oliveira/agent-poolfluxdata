import Link from "next/link";

import type { MonthSel } from "@/lib/admin-month";

/** "← setembro de 2026 · outubro de 2026 (mês atual) · novembro de 2026 →", preservando os outros filtros. */
export default function MonthNav({
  month,
  basePath,
  keep = {},
}: {
  month: MonthSel;
  basePath: string;
  keep?: Record<string, string>;
}) {
  const href = (key: string) => {
    const query = new URLSearchParams({ ...keep, mes: key });
    return `${basePath}?${query}`;
  };
  return (
    <p className="row">
      {month.prev ? <Link href={href(month.prev)}>← mês anterior</Link> : <span className="muted">← mês anterior</span>}
      <strong>{month.label}{month.isCurrent ? " (mês atual)" : ""}</strong>
      {month.next ? <Link href={href(month.next)}>mês seguinte →</Link> : <span className="muted">mês seguinte →</span>}
      {!month.isCurrent && <Link href={`${basePath}${Object.keys(keep).length ? `?${new URLSearchParams(keep)}` : ""}`}>ir para o mês atual</Link>}
    </p>
  );
}
