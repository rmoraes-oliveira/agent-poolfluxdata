import { notFound } from "next/navigation";

import { audit } from "@/lib/admin-audit";
import { requireAdmin } from "@/lib/admin-auth";
import { listPools } from "@/lib/admin-data";
import { getTenant } from "@/lib/admin-queries";
import { brl, dateOnly, int } from "@/lib/format";

import Tabs from "../Tabs";

export const dynamic = "force-dynamic";

export default async function Piscinas({ params }: { params: Promise<{ id: string }> }) {
  await requireAdmin();
  const { id } = await params;
  const tenant = await getTenant(id);
  if (!tenant) notFound();
  await audit("ver_piscinas", id);
  const pools = await listPools(id);

  return (
    <>
      <Tabs id={id} nome={tenant.nome} active="piscinas" />
      <h1>Piscinas ({pools.length})</h1>
      <div className="tablewrap">
        <table>
          <thead><tr><th>Cliente</th><th>Piscina</th><th className="n">Volume (L)</th><th>Tratamento</th>
            <th className="n">Mensalidade</th><th>Equipamentos</th><th>Última visita</th><th>Situação</th><th>Observações</th></tr></thead>
          <tbody>
            {pools.map((p) => (
              <tr key={p.id}>
                <td>{p.client}</td><td>{p.nickname ?? "—"}</td>
                <td className="n">{p.volume_liters ? int(p.volume_liters) : "—"}</td>
                <td>{p.treatment_type ?? "—"}</td>
                <td className="n">{p.monthly_fee ? brl(p.monthly_fee) : "—"}</td>
                <td style={{ whiteSpace: "normal", maxWidth: 240 }}>{p.equipment ? JSON.stringify(p.equipment) : "—"}</td>
                <td>{dateOnly(p.last_visit)}</td>
                <td><span className={`tag ${p.active ? "ativo" : "suspenso"}`}>{p.active ? "ativa" : "inativa"}</span></td>
                <td style={{ whiteSpace: "normal", maxWidth: 240 }}>{p.notes ?? "—"}</td>
              </tr>
            ))}
            {pools.length === 0 && <tr><td colSpan={9} className="muted">Nenhuma piscina cadastrada.</td></tr>}
          </tbody>
        </table>
      </div>
    </>
  );
}
