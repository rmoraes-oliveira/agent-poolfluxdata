import { notFound } from "next/navigation";

import { audit } from "@/lib/admin-audit";
import { requireAdmin } from "@/lib/admin-auth";
import { listClients } from "@/lib/admin-data";
import { getTenant } from "@/lib/admin-queries";
import { brl, dateOnly } from "@/lib/format";

import Tabs from "../Tabs";

export const dynamic = "force-dynamic";

export default async function Clientes({ params }: { params: Promise<{ id: string }> }) {
  await requireAdmin();
  const { id } = await params;
  const tenant = await getTenant(id);
  if (!tenant) notFound();
  await audit("ver_clientes", id);
  const clients = await listClients(id);

  return (
    <>
      <Tabs id={id} nome={tenant.nome} active="clientes" />
      <h1>Clientes ({clients.length})</h1>
      <div className="tablewrap">
        <table>
          <thead><tr><th>Nome</th><th>Telefone</th><th>Endereço</th><th className="n">Dia cobr.</th>
            <th className="n">Piscinas</th><th className="n">Visitas</th><th className="n">Em aberto</th>
            <th>Situação</th><th>Cadastro</th><th>Observações</th></tr></thead>
          <tbody>
            {clients.map((c) => (
              <tr key={c.id}>
                <td>{c.name}</td><td>{c.phone ?? "—"}</td><td>{c.address ?? "—"}</td>
                <td className="n">{c.billing_day ?? "—"}</td><td className="n">{c.pools}</td>
                <td className="n">{c.visits}</td><td className="n">{brl(c.open_balance)}</td>
                <td><span className={`tag ${c.active ? "ativo" : "suspenso"}`}>{c.active ? "ativo" : "inativo"}</span></td>
                <td>{dateOnly(c.created_at)}</td>
                <td style={{ whiteSpace: "normal", maxWidth: 280 }}>{c.notes ?? "—"}</td>
              </tr>
            ))}
            {clients.length === 0 && <tr><td colSpan={10} className="muted">Nenhum cliente cadastrado.</td></tr>}
          </tbody>
        </table>
      </div>
    </>
  );
}
