import Link from "next/link";

import { setLeadStatus } from "../../actions";
import { audit } from "@/lib/admin-audit";
import { requireAdmin } from "@/lib/admin-auth";
import { getPool } from "@/lib/db";
import ColumnChart from "../../ColumnChart";
import { dateTime, int, phoneLabel } from "@/lib/format";

export const dynamic = "force-dynamic";

const STATUS = ["novo", "contatado", "convertido", "descartado"] as const;
const TAG: Record<string, string> = { novo: "trial", contatado: "trial", convertido: "ativo", descartado: "suspenso" };

type Lead = {
  id: string; nome: string; whatsapp_id: string; cidade: string | null; n_clientes: string | null;
  origem: string | null; status: string; tenant_id: string | null; created_at: Date; ja_tecnico: boolean;
};

export default async function LeadsTab({ sp }: { sp: { status?: string; q?: string } }) {
  await requireAdmin();
  const { status, q } = sp;
  const term = (q ?? "").trim().slice(0, 60).replace(/[%_\\]/g, "");
  const filtro = (STATUS as readonly string[]).includes(status ?? "") ? status! : null;
  await audit("ver_leads", null);

  const pool = getPool();
  const [{ rows }, { rows: counts }, { rows: porDia }, { rows: porOrigem }, { rows: porFaixa }] = await Promise.all([
    pool.query<Lead>(
      `select l.id, l.nome, l.whatsapp_id, l.cidade, l.n_clientes, l.origem, l.status, l.tenant_id, l.created_at,
              exists (select 1 from tenant_phones tp where tp.whatsapp_id = l.whatsapp_id) as ja_tecnico
       from leads l
       where ($1::text is null or l.status = $1)
         and ($2 = '' or l.nome ilike '%' || $2 || '%' or l.whatsapp_id like '%' || $2 || '%' or l.cidade ilike '%' || $2 || '%')
       order by l.created_at desc limit 200`,
      [filtro, term]
    ),
    pool.query<{ status: string; n: number }>(`select status, count(*)::int as n from leads group by status`),
    pool.query<{ day: string; n: number }>(
      `with d as (select generate_series((now() at time zone 'America/Sao_Paulo')::date - 29, (now() at time zone 'America/Sao_Paulo')::date, interval '1 day')::date as day),
            r as (select (created_at at time zone 'America/Sao_Paulo')::date as day, count(*)::int as n from leads group by 1)
       select to_char(d.day, 'DD/MM') as day, coalesce(r.n, 0)::int as n from d left join r using (day) order by d.day`
    ),
    pool.query<{ k: string; n: number; convertidos: number }>(
      `select coalesce(origem, 'direto') as k, count(*)::int as n, count(*) filter (where status = 'convertido')::int as convertidos
       from leads group by 1 order by n desc limit 8`
    ),
    pool.query<{ k: string; n: number }>(
      `select coalesce(n_clientes, 'não informado') as k, count(*)::int as n from leads group by 1 order by n desc`
    ),
  ]);
  const total = counts.reduce((a, c) => a + c.n, 0);
  const pct = (a: number, b: number) => (b ? `${Math.round((a / b) * 100)}%` : "—");
  const Bars = ({ items }: { items: { k: string; n: number; extra?: string }[] }) => {
    const max = Math.max(1, ...items.map((i) => i.n));
    return (
      <div className="hbars">
        {items.map((i) => (
          <div key={i.k} className="hrow">
            <span className="hl">{i.k}</span>
            <span className="meter"><span style={{ width: `${(i.n / max) * 100}%` }} /></span>
            <span className="hv">{i.n}{i.extra ? ` · ${i.extra}` : ""}</span>
          </div>
        ))}
        {items.length === 0 && <span className="muted">Sem dados ainda.</span>}
      </div>
    );
  };
  const n = (s: string) => counts.find((c) => c.status === s)?.n ?? 0;

  return (
    <>
      <p className="muted">
        Pedidos do formulário público <code>/teste</code>. Ninguém recebe mensagem automática: você avalia e libera
        o acesso de teste (que envia as boas-vindas).
      </p>

      <section className="sec">
        <h2>Situação dos interessados</h2>
        <div className="cards">
          <div className="card"><div className="k">Total de interessados</div><div className="v">{int(total)}</div></div>
          {STATUS.map((st) => (
            <Link key={st} href={`/admin/funil?aba=interessados&status=${st}`} className="card" style={{ textDecoration: "none", color: "inherit", ...(st === filtro ? { borderColor: "#0b6e99" } : {}) }}>
              <div className="k">{st}</div><div className="v">{n(st)}</div>
              <div className="s">{st === "novo" ? "aguardando avaliação" : `${pct(n(st), total)} do total`}</div>
            </Link>
          ))}
        </div>
      </section>

      <section className="sec">
        <h2>Entrada de interessados <span className="muted sub">· últimos 30 dias</span></h2>
        <div className="charts">
          <ColumnChart title="Novos interessados por dia" data={porDia.map((d) => ({ label: d.day, value: d.n }))} format={(v) => int(Math.round(v))} />
          <figure className="chart">
            <figcaption><span>De onde vêm</span><strong>origem</strong></figcaption>
            <Bars items={porOrigem.map((o) => ({ k: o.k, n: o.n, extra: o.convertidos ? `${o.convertidos} convertido(s)` : undefined }))} />
            <figcaption style={{ marginTop: 16 }}><span>Tamanho da carteira</span><strong>clientes</strong></figcaption>
            <Bars items={porFaixa} />
          </figure>
        </div>
      </section>

      <section className="sec">
        <h2>Lista</h2>
        <form method="get" action="/admin/funil" className="row" style={{ marginBottom: 10 }}>
          <input type="hidden" name="aba" value="interessados" />
          {filtro && <input type="hidden" name="status" value={filtro} />}
          <input name="q" defaultValue={term} maxLength={60} placeholder="Buscar por nome, número ou cidade" style={{ minWidth: 280 }} />
          <button className="btn" type="submit">Buscar</button>
          {(filtro || term) && <Link href="/admin/funil?aba=interessados">Limpar</Link>}
        </form>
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
      </section>
    </>
  );
}
