import Link from "next/link";

import { setLeadStatus } from "../../actions";
import { audit } from "@/lib/admin-audit";
import { requireAdmin } from "@/lib/admin-auth";
import { getPool } from "@/lib/db";
import { dateTime, phoneLabel } from "@/lib/format";

export const dynamic = "force-dynamic";

const STATUS = ["novo", "contatado", "convertido", "descartado"] as const;
const TAG: Record<string, string> = { novo: "trial", contatado: "trial", convertido: "ativo", descartado: "suspenso" };

type Lead = {
  id: string; nome: string; whatsapp_id: string; cidade: string | null; n_clientes: string | null;
  origem: string | null; status: string; tenant_id: string | null; created_at: Date; ja_tecnico: boolean;
};

export default async function Leads({ searchParams }: { searchParams: Promise<{ status?: string }> }) {
  await requireAdmin();
  const { status } = await searchParams;
  const filtro = (STATUS as readonly string[]).includes(status ?? "") ? status! : null;
  await audit("ver_leads", null);

  const pool = getPool();
  const [{ rows }, { rows: counts }] = await Promise.all([
    pool.query<Lead>(
      `select l.id, l.nome, l.whatsapp_id, l.cidade, l.n_clientes, l.origem, l.status, l.tenant_id, l.created_at,
              exists (select 1 from tenant_phones tp where tp.whatsapp_id = l.whatsapp_id) as ja_tecnico
       from leads l
       where ($1::text is null or l.status = $1)
       order by l.created_at desc limit 200`,
      [filtro]
    ),
    pool.query<{ status: string; n: number }>(`select status, count(*)::int as n from leads group by status`),
  ]);
  const n = (s: string) => counts.find((c) => c.status === s)?.n ?? 0;

  return (
    <>
      <h1>Interessados em testar</h1>
      <p className="muted">
        Pedidos do formulário público <code>/teste</code>. Ninguém recebe mensagem automática: você avalia e libera
        o acesso de teste (que envia as boas-vindas).
      </p>
      <div className="cards">
        {STATUS.map((s) => (
          <Link key={s} href={`/admin/leads?status=${s}`} className="card">
            <div className="k">{s}</div><div className="v">{n(s)}</div>
          </Link>
        ))}
      </div>
      {filtro && <p><Link href="/admin/leads">← ver todos</Link></p>}
      <div className="tablewrap">
        <table>
          <thead><tr><th>Quando</th><th>Nome</th><th>WhatsApp</th><th>Cidade</th><th>Clientes</th><th>Origem</th><th>Situação</th><th>Ações</th></tr></thead>
          <tbody>
            {rows.map((l) => (
              <tr key={l.id}>
                <td>{dateTime(l.created_at)}</td>
                <td>{l.tenant_id ? <Link href={`/admin/tenants/${l.tenant_id}`}>{l.nome}</Link> : l.nome}</td>
                <td>{phoneLabel(l.whatsapp_id)}{l.ja_tecnico && l.status !== "convertido" ? " (já é técnico)" : ""}</td>
                <td>{l.cidade ?? "—"}</td><td>{l.n_clientes ?? "—"}</td><td>{l.origem ?? "—"}</td>
                <td><span className={`tag ${TAG[l.status]}`}>{l.status}</span></td>
                <td>
                  {l.status !== "convertido" && !l.ja_tecnico && (
                    <Link href={`/admin/trials/new?lead=${l.id}&nome=${encodeURIComponent(l.nome)}&whatsapp=${encodeURIComponent(l.whatsapp_id.replace(/\D/g, "").replace(/^55/, ""))}`}>Liberar teste</Link>
                  )}
                  {l.status !== "convertido" && (["contatado", "descartado"] as const).filter((s) => s !== l.status).map((s) => (
                    <form key={s} action={setLeadStatus} style={{ display: "inline", marginLeft: 8 }}>
                      <input type="hidden" name="leadId" value={l.id} />
                      <input type="hidden" name="status" value={s} />
                      <button className="btn ghost" type="submit">{s === "contatado" ? "Marcar contatado" : "Descartar"}</button>
                    </form>
                  ))}
                </td>
              </tr>
            ))}
            {rows.length === 0 && <tr><td colSpan={8} className="muted">Nenhum interessado ainda.</td></tr>}
          </tbody>
        </table>
      </div>
    </>
  );
}
