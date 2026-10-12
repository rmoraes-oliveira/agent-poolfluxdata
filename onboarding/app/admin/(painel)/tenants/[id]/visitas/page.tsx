import Link from "next/link";
import { notFound } from "next/navigation";

import { audit } from "@/lib/admin-audit";
import { requireAdmin } from "@/lib/admin-auth";
import { listVisits, parsePage } from "@/lib/admin-data";
import { getTenant } from "@/lib/admin-queries";
import { checklistLabel, dateTime } from "@/lib/format";

import Tabs from "../Tabs";

export const dynamic = "force-dynamic";

const FILTERS = [
  ["", "Todas"],
  ["completed", "Concluídas"],
  ["scheduled", "Agendadas"],
  ["cancelled", "Canceladas"],
] as const;

export default async function Visitas({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ status?: string; pagina?: string }>;
}) {
  await requireAdmin();
  const { id } = await params;
  const { status, pagina } = await searchParams;
  const tenant = await getTenant(id);
  if (!tenant) notFound();

  const current = parsePage(pagina);
  const visits = await listVisits(id, status ?? null, current);
  await audit("ver_visitas", id, `status=${status || "todas"} pagina=${current}`);
  const href = (st: string, p: number) =>
    `/admin/tenants/${id}/visitas?${new URLSearchParams({ ...(st ? { status: st } : {}), pagina: String(p) })}`;

  return (
    <>
      <Tabs id={id} nome={tenant.nome} active="visitas" />
      <h1>Visitas e agenda ({visits.total})</h1>
      <p className="row">
        {FILTERS.map(([value, label]) => (
          <Link key={value} href={href(value, 1)}
            style={(status ?? "") === value ? { fontWeight: 700, textDecoration: "underline" } : undefined}>{label}</Link>
        ))}
      </p>
      <div className="tablewrap">
        <table>
          <thead><tr><th>Data</th><th>Status</th><th>Cliente</th><th>Piscina</th><th>Medições</th>
            <th>Produtos</th><th>Fotos</th><th>Repete</th><th>Observações</th></tr></thead>
          <tbody>
            {visits.rows.map((v) => (
              <tr key={v.id}>
                <td>{dateTime(v.visit_date ?? v.scheduled_date)}</td>
                <td><span className={`tag ${v.status === "completed" ? "ativo" : v.status === "cancelled" ? "suspenso" : "trial"}`}>{v.status}</span></td>
                <td>{v.client}</td><td>{v.pool ?? "—"}</td><td>{checklistLabel(v.checklist)}</td>
                <td style={{ whiteSpace: "normal", maxWidth: 220 }}>{v.products ?? "—"}</td>
                <td>
                  {v.photos === 0 ? "—" : Array.from({ length: v.photos }, (_, i) => (
                    <a key={i} href={`/admin/foto?visita=${v.id}&i=${i}`} target="_blank" rel="noreferrer">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={`/admin/foto?visita=${v.id}&i=${i}`} alt={`Foto ${i + 1}`} loading="lazy"
                        width={44} height={44} style={{ objectFit: "cover", borderRadius: 6, marginRight: 4 }} />
                    </a>
                  ))}
                </td>
                <td>{v.recurrence_type ?? "—"}</td>
                <td style={{ whiteSpace: "normal", maxWidth: 280 }}>{v.notes ?? "—"}</td>
              </tr>
            ))}
            {visits.rows.length === 0 && <tr><td colSpan={9} className="muted">Nenhuma visita.</td></tr>}
          </tbody>
        </table>
      </div>
      <p className="row muted">
        Página {visits.page} de {visits.pages}
        {visits.page > 1 && <Link href={href(status ?? "", visits.page - 1)}>← anterior</Link>}
        {visits.page < visits.pages && <Link href={href(status ?? "", visits.page + 1)}>próxima →</Link>}
      </p>
    </>
  );
}
