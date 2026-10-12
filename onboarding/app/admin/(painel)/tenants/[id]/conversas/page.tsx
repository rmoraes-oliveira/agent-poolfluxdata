import Link from "next/link";
import { notFound } from "next/navigation";

import { audit } from "@/lib/admin-audit";
import { requireAdmin } from "@/lib/admin-auth";
import { listMessages, parsePage } from "@/lib/admin-data";
import { getTenant } from "@/lib/admin-queries";
import { dateTime } from "@/lib/format";

import Tabs from "../Tabs";

export const dynamic = "force-dynamic";

export default async function Conversas({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ pagina?: string }>;
}) {
  await requireAdmin();
  const { id } = await params;
  const { pagina } = await searchParams;
  const tenant = await getTenant(id);
  if (!tenant) notFound();

  const current = parsePage(pagina);
  const messages = await listMessages(id, current);
  await audit("ver_conversas", id, `pagina=${current}`);
  const href = (p: number) => `/admin/tenants/${id}/conversas?pagina=${p}`;

  return (
    <>
      <Tabs id={id} nome={tenant.nome} active="conversas" />
      <h1>Conversas com o assistente ({messages.total} mensagens)</h1>
      <p className="muted">
        Acesso registrado na auditoria. Mais recentes primeiro. Aqui aparece só o texto e o horário.
      </p>
      <div className="tablewrap">
        <table>
          <thead><tr><th>Quando</th><th>Quem</th><th>Mensagem</th></tr></thead>
          <tbody>
            {messages.rows.map((m) => (
              <tr key={m.id}>
                <td>{dateTime(m.created_at)}</td>
                <td><span className={`tag ${m.direction === "in" ? "" : "ativo"}`}>{m.direction === "in" ? "técnico" : "assistente"}</span></td>
                <td style={{ whiteSpace: "pre-wrap", maxWidth: 760 }}>{m.content ?? "—"}</td>
              </tr>
            ))}
            {messages.rows.length === 0 && <tr><td colSpan={3} className="muted">Nenhuma mensagem.</td></tr>}
          </tbody>
        </table>
      </div>
      <p className="row muted">
        Página {messages.page} de {messages.pages}
        {messages.page > 1 && <Link href={href(messages.page - 1)}>← mais recentes</Link>}
        {messages.page < messages.pages && <Link href={href(messages.page + 1)}>mais antigas →</Link>}
      </p>
    </>
  );
}
