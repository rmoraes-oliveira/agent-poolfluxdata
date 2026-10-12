import { notFound } from "next/navigation";

import { audit } from "@/lib/admin-audit";
import { requireAdmin } from "@/lib/admin-auth";
import { listCharges } from "@/lib/admin-data";
import { getTenant } from "@/lib/admin-queries";
import { brl, dateOnly, dateTime } from "@/lib/format";

import Tabs from "../Tabs";

export const dynamic = "force-dynamic";

export default async function Cobrancas({ params }: { params: Promise<{ id: string }> }) {
  await requireAdmin();
  const { id } = await params;
  const tenant = await getTenant(id);
  if (!tenant) notFound();
  await audit("ver_cobrancas", id);
  const charges = await listCharges(id);
  const sum = (status: string) => charges.filter((c) => c.status === status).reduce((a, c) => a + c.amount, 0);

  return (
    <>
      <Tabs id={id} nome={tenant.nome} active="cobrancas" />
      <h1>Cobranças dos clientes ({charges.length})</h1>
      <div className="cards">
        <div className="card"><div className="k">Pagas (total)</div><div className="v">{brl(sum("paid"))}</div></div>
        <div className="card"><div className="k">Pendentes</div><div className="v">{brl(sum("pending"))}</div></div>
        <div className="card"><div className="k">Atrasadas</div><div className="v">{brl(sum("overdue"))}</div></div>
        <div className="card"><div className="k">Canceladas</div><div className="v">{brl(sum("cancelled"))}</div></div>
      </div>
      <div className="tablewrap" style={{ marginTop: 14 }}>
        <table>
          <thead><tr><th>Criada em</th><th>Cliente</th><th className="n">Valor</th><th>Status</th><th>Vencimento</th>
            <th>Pago em</th><th>Forma</th><th>Link de pagamento</th></tr></thead>
          <tbody>
            {charges.map((c) => (
              <tr key={c.id}>
                <td>{dateTime(c.created_at)}</td><td>{c.client}</td><td className="n">{brl(c.amount)}</td>
                <td>{c.status}</td><td>{dateOnly(c.due_date)}</td><td>{dateTime(c.paid_at)}</td>
                <td>{c.payment_method ?? "—"}</td><td>{c.has_link ? "gerado" : "—"}</td>
              </tr>
            ))}
            {charges.length === 0 && <tr><td colSpan={8} className="muted">Nenhuma cobrança.</td></tr>}
          </tbody>
        </table>
      </div>
    </>
  );
}
