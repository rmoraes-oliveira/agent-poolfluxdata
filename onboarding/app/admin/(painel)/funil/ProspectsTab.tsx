import Link from "next/link";

import { markProspectsContacted, setProspectHandled, setProspectOptOut } from "../../actions";
import ColumnChart from "../../ColumnChart";
import { audit } from "@/lib/admin-audit";
import { requireAdmin } from "@/lib/admin-auth";
import { getPool } from "@/lib/db";
import { dateTime, int, phoneLabel } from "@/lib/format";

export const dynamic = "force-dynamic";

type Prospect = {
  whatsapp_id: string; nome: string | null; perfil: string | null; origem: string; replied_at: Date;
  reply_count: number; last_reply: string | null; handled: boolean; ja_tecnico: boolean;
  opted_out_at: Date | null; opt_out_source: string | null;
};

export default async function ProspectsTab({ sp }: { sp: { ver?: string; q?: string; lote?: string } }) {
  await requireAdmin();
  const { ver, q, lote } = sp;
  const term = (q ?? "").trim().slice(0, 60);
  const origemLote = (lote ?? "").slice(0, 30);
  const filtro = ver === "tratadas" ? "tratadas" : ver === "todas" ? "todas" : "pendentes";
  await audit("ver_prospects", null);

  const pool = getPool();
  const [{ rows }, { rows: totals }, { rows: porDia }, { rows: origens }, { rows: proximo }] = await Promise.all([
    pool.query<Prospect>(
      `select p.whatsapp_id, p.nome, p.perfil, p.origem, p.replied_at, p.reply_count, p.last_reply, p.handled, p.opted_out_at, p.opt_out_source,
              exists (select 1 from tenant_phones tp where tp.whatsapp_id = p.whatsapp_id) as ja_tecnico
       from prospects p
       where p.replied_at is not null
         and ($1 = 'todas' or ($1 = 'pendentes' and not p.handled) or ($1 = 'tratadas' and p.handled))
         and ($2 = '' or p.nome ilike '%' || $2 || '%' or p.whatsapp_id like '%' || $2 || '%' or p.last_reply ilike '%' || $2 || '%')
       order by p.replied_at desc limit 200`,
      [filtro, term.replace(/[%_\\]/g, "")]
    ),
    pool.query<{ origem: string; total: number; abordados: number; responderam: number; pendentes: number; saidas: number }>(
      `select origem, count(*)::int as total, count(contacted_at)::int as abordados, count(replied_at)::int as responderam, count(opted_out_at)::int as saidas,
              count(*) filter (where replied_at is not null and not handled)::int as pendentes
       from prospects group by origem order by total desc`
    ),
    pool.query<{ day: string; n: number }>(
      `with d as (select generate_series((now() at time zone 'America/Sao_Paulo')::date - 29, (now() at time zone 'America/Sao_Paulo')::date, interval '1 day')::date as day),
            r as (select (replied_at at time zone 'America/Sao_Paulo')::date as day, count(*)::int as n from prospects
                  where replied_at is not null group by 1)
       select to_char(d.day, 'DD/MM') as day, coalesce(r.n, 0)::int as n from d left join r using (day) order by d.day`
    ),
    pool.query<{ origem: string }>(`select distinct origem from prospects order by 1`),
    pool.query<{ whatsapp_id: string; nome: string | null; origem: string }>(
      `select whatsapp_id, nome, origem from prospects
       where contacted_at is null and opted_out_at is null and ($1 = '' or origem = $1)
         and not exists (select 1 from tenant_phones tp where tp.whatsapp_id = prospects.whatsapp_id)
       order by created_at, whatsapp_id limit 20`,
      [origemLote]
    ),
  ]);
  const soma = (k: "total" | "abordados" | "responderam" | "pendentes" | "saidas") => totals.reduce((a, t) => a + t[k], 0);

  const taxa = (n: number, d: number) => (d ? `${((n / d) * 100).toFixed(1)}%` : "—");
  const link = (over: Record<string, string>) => {
    const base: Record<string, string> = { aba: "prospeccao", ver: filtro, ...(term ? { q: term } : {}), ...(origemLote ? { lote: origemLote } : {}), ...over };
    return `/admin/funil?${new URLSearchParams(base).toString()}`;
  };

  return (
    <>
      <p className="muted">
        O agente <strong>não responde</strong> a esses números: a resposta fica aqui para você tratar à mão. Quem virar
        técnico volta ao fluxo normal.
      </p>

      <section className="sec">
        <h2>Resultado da prospecção</h2>
        <div className="cards">
          <div className="card"><div className="k">Cadastrados</div><div className="v">{int(soma("total"))}</div></div>
          <div className="card"><div className="k">Abordados</div><div className="v">{int(soma("abordados"))}</div>
            <div className="s">{taxa(soma("abordados"), soma("total"))} da base</div></div>
          <div className="card"><div className="k">Responderam</div><div className="v">{int(soma("responderam"))}</div>
            <div className="s">{taxa(soma("responderam"), soma("abordados"))} dos abordados</div></div>
          <div className="card"><div className="k">Pediram para sair</div><div className="v">{soma("saidas")}</div>
            <div className="s">{taxa(soma("saidas"), soma("abordados"))} dos abordados · fora de lotes e follow-ups</div></div>
          <div className="card" style={soma("pendentes") > 0 ? { borderColor: "#0b6e99" } : undefined}>
            <div className="k">A tratar</div><div className="v">{soma("pendentes")}</div></div>
        </div>
        <div className="tablewrap" style={{ marginTop: 16 }}>
          <table>
            <thead><tr><th>Origem</th><th className="n">Cadastrados</th><th className="n">Abordados</th><th className="n">Responderam</th><th className="n">Resposta / abordados</th><th className="n">Saíram</th><th className="n">A tratar</th></tr></thead>
            <tbody>
              {totals.map((t) => (
                <tr key={t.origem}>
                  <td>{t.origem}</td><td className="n">{int(t.total)}</td><td className="n">{int(t.abordados)}</td>
                  <td className="n">{t.responderam}</td><td className="n">{taxa(t.responderam, t.abordados)}</td><td className="n">{t.saidas}</td><td className="n">{t.pendentes}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="sec">
        <h2>Respostas por dia <span className="muted sub">· últimos 30 dias</span></h2>
        <div className="charts">
          <ColumnChart title="Respostas de prospects" data={porDia.map((d) => ({ label: d.day, value: d.n }))} format={(n) => int(Math.round(n))} />
        </div>
      </section>

      <section className="sec">
        <h2>Próximo lote</h2>
        <p className="muted" style={{ marginTop: 0 }}>
          Os próximos 20 ainda não abordados. Abra cada conversa, envie e, no fim, marque o lote como abordado.
        </p>
        <p className="row" style={{ gap: 8 }}>
          {[["", "Todas as origens"] as [string, string], ...origens.map((o) => [o.origem, o.origem] as [string, string])].map(([key, label]) => (
            <Link key={key || "todas"} href={link({ lote: key })} className="tag"
              style={key === origemLote ? { background: "#0b6e99", color: "#fff", textDecoration: "none" } : { textDecoration: "none" }}>{label}</Link>
          ))}
        </p>
        <form action={markProspectsContacted}>
          <div className="tablewrap">
            <table>
              <thead><tr><th>Nome</th><th>WhatsApp</th><th>Origem</th></tr></thead>
              <tbody>
                {proximo.map((p) => (
                  <tr key={p.whatsapp_id}>
                    <td>{p.nome ?? "—"}<input type="hidden" name="whatsappId" value={p.whatsapp_id} /></td>
                    <td><a href={`https://wa.me/${p.whatsapp_id.replace(/\D/g, "")}`} target="_blank" rel="noreferrer">{phoneLabel(p.whatsapp_id)}</a></td>
                    <td>{p.origem}</td>
                  </tr>
                ))}
                {proximo.length === 0 && <tr><td colSpan={3} className="muted">Todos desta origem já foram abordados.</td></tr>}
              </tbody>
            </table>
          </div>
          {proximo.length > 0 && <p><button className="btn" type="submit">Marcar estes {proximo.length} como abordados</button></p>}
        </form>
      </section>

      <section className="sec">
        <h2>Respostas</h2>
        <form method="get" action="/admin/funil" className="row" style={{ marginBottom: 10 }}>
          <input type="hidden" name="aba" value="prospeccao" />
          <input type="hidden" name="ver" value={filtro} />
          {origemLote && <input type="hidden" name="lote" value={origemLote} />}
          <input name="q" defaultValue={term} maxLength={60} placeholder="Buscar por nome, número ou texto" style={{ minWidth: 280 }} />
          <button className="btn" type="submit">Buscar</button>
          {term && <Link href={link({ q: "" })}>Limpar</Link>}
          <span style={{ marginLeft: "auto" }}>
            {(["pendentes", "tratadas", "todas"] as const).map((v) => (
              <Link key={v} href={link({ ver: v })} className="tag"
                style={{ marginLeft: 6, textDecoration: "none", ...(v === filtro ? { background: "#0b6e99", color: "#fff" } : {}) }}>{v}</Link>
            ))}
          </span>
        </form>
      <div className="tablewrap">
        <table>
          <thead><tr><th>Última resposta</th><th>Nome</th><th>WhatsApp</th><th>Origem</th><th>Mensagem</th><th>Ações</th></tr></thead>
          <tbody>
            {rows.map((p) => (
              <tr key={p.whatsapp_id}>
                <td>{dateTime(p.replied_at)}{p.reply_count > 1 ? ` (${p.reply_count}x)` : ""}</td>
                <td>{p.nome ?? p.perfil ?? "—"}</td>
                <td>
                  <a href={`https://wa.me/${p.whatsapp_id.replace(/\D/g, "")}`} target="_blank" rel="noreferrer">{phoneLabel(p.whatsapp_id)}</a>
                  {p.ja_tecnico ? " (já é técnico)" : ""}
                  {p.opted_out_at && <> <span className="tag suspenso">pediu para sair{p.opt_out_source === "auto" ? " (auto)" : ""}</span></>}
                </td>
                <td>{p.origem}</td>
                <td>{p.last_reply ?? "—"}</td>
                <td>
                  {!p.ja_tecnico && !p.opted_out_at && (
                    <Link href={`/admin/trials/new?nome=${encodeURIComponent(p.nome ?? "")}&whatsapp=${encodeURIComponent(p.whatsapp_id.replace(/\D/g, "").replace(/^55/, ""))}`}>Liberar teste</Link>
                  )}
                  <form action={setProspectOptOut} style={{ display: "inline", marginLeft: 8 }}>
                    <input type="hidden" name="whatsappId" value={p.whatsapp_id} />
                    <input type="hidden" name="out" value={p.opted_out_at ? "0" : "1"} />
                    <button className="btn ghost" type="submit">{p.opted_out_at ? "Voltou a querer" : "Pediu para sair"}</button>
                  </form>
                  <form action={setProspectHandled} style={{ display: "inline", marginLeft: 8 }}>
                    <input type="hidden" name="whatsappId" value={p.whatsapp_id} />
                    <input type="hidden" name="handled" value={p.handled ? "0" : "1"} />
                    <button className="btn ghost" type="submit">{p.handled ? "Reabrir" : "Marcar tratada"}</button>
                  </form>
                </td>
              </tr>
            ))}
            {rows.length === 0 && <tr><td colSpan={6} className="muted">Nenhuma resposta {filtro === "todas" ? "ainda" : filtro === "tratadas" ? "tratada" : "pendente"}.</td></tr>}
          </tbody>
        </table>
      </div>
      </section>
    </>
  );
}
