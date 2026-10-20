import Link from "next/link";

import { setAiBalance } from "../actions";

import { requireAdmin } from "@/lib/admin-auth";
import { parsePage } from "@/lib/admin-data";
import { ATTENTION_LABELS, getAttention } from "@/lib/admin-insights";
import { moneyConfig, moneyFor, moneyForTotals, stripeFeesConfigured } from "@/lib/admin-money";
import { parseMonth } from "@/lib/admin-month";
import {
  getAiBalances,
  getPlatformDaily,
  getSituacaoCounts,
  getSummary,
  getWhatsappHealth,
  ORDER_KEYS,
  searchTenants,
  SITUACAO_OPTIONS,
  TENANTS_PAGE_SIZE,
} from "@/lib/admin-queries";
import { brl, dateOnly, dateTime, int, phoneLabel, usd } from "@/lib/format";

import ColumnChart from "../ColumnChart";
import MonthNav from "../MonthNav";

export const dynamic = "force-dynamic";

const COST_ALERT_USD = Number(process.env.ADMIN_AI_COST_ALERT_USD ?? "3");

type Params = { q?: string; pagina?: string; mes?: string; situacao?: string; ordem?: string; dir?: string };

export default async function Dashboard({ searchParams }: { searchParams: Promise<Params> }) {
  await requireAdmin();
  const sp = await searchParams;
  const term = (sp.q ?? "").trim().slice(0, 60);
  const month = parseMonth(sp.mes);
  const situacao = SITUACAO_OPTIONS.some(([key]) => key === sp.situacao) ? sp.situacao! : "";
  const order = ORDER_KEYS.includes(sp.ordem ?? "") ? sp.ordem! : "";
  const dir = sp.dir === "asc" ? "asc" : "desc";
  const cfg = moneyConfig();

  const [summary, found, health, counts, attention, daily, balances] = await Promise.all([
    getSummary(month),
    searchTenants({ q: term, page: parsePage(sp.pagina), month, situacao, order, dir }),
    getWhatsappHealth(),
    getSituacaoCounts(),
    getAttention(month, COST_ALERT_USD),
    getPlatformDaily(month),
    getAiBalances(),
  ]);
  const tenants = found.rows;
  const totals = moneyForTotals(
    { payingCount: summary.paying, paid: summary.paid_month, paidCount: summary.paid_count_month, costUsd: summary.cost_month },
    cfg
  );
  const feesOn = stripeFeesConfigured(cfg);
  const deliveryRate = health.cold_judged > 0 ? health.cold_delivered / health.cold_judged : null;
  const lowDelivery = deliveryRate !== null && health.cold_judged >= 15 && deliveryRate < 0.7;
  const runsTotal = summary.llm_runs_month + summary.failed_month;

  // Todos os filtros (busca, situação, ordenação, mês) acompanham os links.
  const href = (over: Record<string, string | null>) => {
    const base: Record<string, string> = {
      ...(term ? { q: term } : {}),
      ...(situacao ? { situacao } : {}),
      ...(order ? { ordem: order, dir } : {}),
      ...(month.isCurrent ? {} : { mes: month.key }),
    };
    for (const [k, v] of Object.entries(over)) {
      if (v === null) delete base[k];
      else base[k] = v;
    }
    const query = new URLSearchParams(base).toString();
    return `/admin${query ? `?${query}` : ""}`;
  };
  const sortHref = (key: string) => href({ ordem: key, dir: order === key && dir === "desc" ? "asc" : "desc", pagina: null });
  const Th = ({ k, label, n }: { k: string; label: string; n?: boolean }) => (
    <th className={n ? "n" : undefined}>
      <Link href={sortHref(k)} style={{ color: "inherit" }}>
        {label}{order === k ? (dir === "asc" ? " ▲" : " ▼") : ""}
      </Link>
    </th>
  );

  const from = found.total === 0 ? 0 : (found.page - 1) * TENANTS_PAGE_SIZE + 1;
  const to = (found.page - 1) * TENANTS_PAGE_SIZE + tenants.length;
  const exportQuery = new URLSearchParams({
    tipo: "tecnicos",
    ...(term ? { q: term } : {}),
    ...(situacao ? { situacao } : {}),
    ...(order ? { ordem: order, dir } : {}),
    mes: month.key,
  }).toString();

  return (
    <>
      <h1>Visão geral — {month.label}</h1>
      <MonthNav month={month} basePath="/admin" keep={{ ...(term ? { q: term } : {}), ...(situacao ? { situacao } : {}) }} />

      <details open={attention.length > 0 && attention.length <= 12} className="card" style={{ marginBottom: 14 }}>
        <summary style={{ cursor: "pointer", fontWeight: 600 }}>
          {attention.length === 0 ? "Nada exige a sua atenção agora ✅" : `Precisam de atenção (${attention.length})`}
        </summary>
        {attention.length > 0 && (
          <ul style={{ margin: "10px 0 0", paddingLeft: 18 }}>
            {attention.map((a, i) => (
              <li key={`${a.id}-${a.kind}-${i}`} style={{ margin: "4px 0" }}>
                <span className={`tag ${a.severity === "alta" ? "suspenso" : a.severity === "media" ? "trial" : ""}`}>
                  {ATTENTION_LABELS[a.kind] ?? a.kind}
                </span>{" "}
                <Link href={`/admin/tenants/${a.id}`}>{a.nome}</Link> — {a.detail}
              </li>
            ))}
          </ul>
        )}
      </details>

      <section className="sec">
        <h2>Receita</h2>
        <div className="cards hero">
          <div className="card big" style={totals.margin < 0 ? { borderColor: "#b3261e" } : undefined}>
            <div className="k">Margem estimada do mês</div><div className="v">{brl(totals.margin)}</div>
            <div className="s">assinaturas {brl(totals.subscription)} + comissão {brl(totals.commission)} − IA {brl(totals.aiCostBrl)}{feesOn ? ` − taxas ${brl(totals.stripeFees)}` : ""}</div>
            <div className="s">{feesOn ? "" : "taxas do Stripe não configuradas (STRIPE_FEE_PERCENT/FIXED) · "}câmbio R$ {cfg.usdBrl.toLocaleString("pt-BR")}/US$</div></div>
          <div className="card big"><div className="k">Assinantes pagantes</div><div className="v">{summary.paying}</div>
            <div className="s">≈ {brl(totals.subscription)} no mês (preço do plano × pagantes)</div></div>
          <div className="card big"><div className="k">Técnicos ativos</div><div className="v">{summary.active}</div>
            <div className="s">{summary.tenants_total} cadastrados · {summary.trials} em teste</div></div>
        </div>
        <div className="cards">
          <div className="card"><div className="k">Cobranças pagas no mês (clientes finais)</div><div className="v">{brl(summary.paid_month)}</div>
            <div className="s">comissão de {cfg.platformFeePct}% ≈ {brl(totals.commission)}</div></div>
          <div className="card"><div className="k">Testes convertidos em assinatura</div>
            <div className="v">{summary.trials_converted}<span className="of"> de {summary.trials_ever}</span></div>
            <div className="meter"><span style={{ width: `${summary.trials_ever > 0 ? (summary.trials_converted / summary.trials_ever) * 100 : 0}%` }} /></div>
            <div className="s">{summary.trials_ever > 0 ? `${Math.round((summary.trials_converted / summary.trials_ever) * 100)}% de todos os testes` : "nenhum teste criado ainda"} · <Link href="/admin/funil?aba=testes">ver funil</Link></div></div>
          <div className="card" style={lowDelivery ? { borderColor: "#b3261e", background: "#fde0e0" } : undefined}>
            <div className="k">Saúde do WhatsApp (24 h)</div>
            <div className="v">{deliveryRate === null ? "—" : `${Math.round(deliveryRate * 100)}% entregues`}</div>
            <div className="meter"><span className={lowDelivery ? "bad" : undefined} style={{ width: `${deliveryRate === null ? 0 : deliveryRate * 100}%` }} /></div>
            <div className="s">{health.cold_24h} frias de {health.sent_24h} enviadas · {health.cold_read} lidas · {health.cold_errors} com erro</div>
            <div className="s">{lowDelivery ? "⚠️ entrega baixa: o número pode estar limitado" : "fria = destinatário não escreveu nas 24 h anteriores"}</div></div>
        </div>
      </section>

      <section className="sec">
        <h2>Uso e IA <span className="muted sub">· {month.label}</span></h2>
        <div className="charts">
          <ColumnChart title="Mensagens recebidas por dia" data={daily.map((d) => ({ label: d.day, value: d.msgs }))} format={(n) => int(Math.round(n))} />
          <ColumnChart title="Custo de IA por dia" data={daily.map((d) => ({ label: d.day, value: d.cost }))} format={(n) => usd(n)} />
        </div>
        <div className="cards">
          <div className="card"><div className="k">Mensagens recebidas (mês)</div><div className="v">{int(summary.msgs_month)}</div>
            <div className="s">{int(summary.llm_runs_month)} com IA · {int(summary.commands_month)} sem IA</div></div>
          <div className="card" style={summary.failed_month > 0 ? { borderColor: "#b3261e" } : undefined}>
            <div className="k">Execuções do agente (mês)</div><div className="v">{int(runsTotal)}</div>
            <div className="s">{summary.failed_month} não processadas · {summary.tool_err_runs_month} com erro de ferramenta · média {(summary.avg_ms_month / 1000).toFixed(1).replace(".", ",")} s</div></div>
          <div className="card"><div className="k">Tokens de IA (mês)</div><div className="v">{int(summary.tokens_month)}</div>
            <div className="s">custo {usd(summary.cost_month)}</div></div>
        </div>
      </section>

      <section className="sec">
        <h2>Saldo de IA <span className="muted sub">· estimado (OpenAI e Groq não têm API de saldo)</span></h2>
        <div className="cards">
          {balances.map((b) => {
            const low = b.estimated !== null && ((b.daysLeft !== null && b.daysLeft < 7) || b.estimated < 2);
            return (
              <div key={b.provider} className="card" style={low ? { borderColor: "#b3261e", background: "#fde0e0" } : undefined}>
                <div className="k">{b.label}</div>
                <div className="v">{b.estimated === null ? "—" : usd(b.estimated)}</div>
                <div className="s">
                  {b.estimated === null
                    ? "informe o saldo do painel do provedor para começar"
                    : `${usd(b.informed ?? 0)} em ${dateTime(b.asOf)} − ${usd(b.spent)} gastos desde então`}
                </div>
                <div className="s">
                  {b.daysLeft === null ? "ritmo: sem gasto nos últimos 7 dias" : `ritmo ${usd(b.perDay)}/dia · dura ~${Math.floor(b.daysLeft)} dia(s)`}
                  {low ? " · ⚠️ saldo baixo" : ""}
                </div>
                <form action={setAiBalance} className="row" style={{ marginTop: 10, gap: 8 }}>
                  <input type="hidden" name="provider" value={b.provider} />
                  <input name="balance" inputMode="decimal" placeholder="saldo atual (US$)" required style={{ width: 150 }} />
                  <button className="btn ghost" type="submit">Atualizar</button>
                </form>
              </div>
            );
          })}
        </div>
        <p className="muted" style={{ marginTop: 10 }}>
          Informe o saldo que o painel do provedor mostra; o painel desconta o gasto registrado depois disso. Uso fora do
          agente (testes, outras chaves) não entra na conta: recalibre de vez em quando.
        </p>
      </section>

      <h2 className="sec">Técnicos{term ? ` — busca por "${term}"` : ""} <span className="muted" style={{ fontWeight: 400, fontSize: 13 }}>· números de {month.label}</span></h2>
      <p className="row" style={{ gap: 8, margin: "0 0 16px" }}>
        {[["", "Todos"] as [string, string], ...SITUACAO_OPTIONS].map(([key, label]) => {
          const n = key === "" ? counts.total : counts[key];
          const active = key === situacao;
          return (
            <Link key={key || "todos"} href={href({ situacao: key || null, pagina: null })}
              className="tag" style={active ? { background: "#0b6e99", color: "#fff", textDecoration: "none" } : { textDecoration: "none" }}>
              {label} ({n})
            </Link>
          );
        })}
      </p>
      <form method="get" action="/admin" className="row" style={{ marginBottom: 18, gap: 12 }}>
        <input name="q" defaultValue={term} maxLength={60} placeholder="Buscar por nome ou celular" style={{ minWidth: 280 }} />
        {situacao && <input type="hidden" name="situacao" value={situacao} />}
        {order && <input type="hidden" name="ordem" value={order} />}
        {order && <input type="hidden" name="dir" value={dir} />}
        {!month.isCurrent && <input type="hidden" name="mes" value={month.key} />}
        <button className="btn" type="submit">Buscar</button>
        {(term || situacao || order) && <Link href={href({ q: null, situacao: null, ordem: null, dir: null, pagina: null })}>Limpar</Link>}
        <a href={`/admin/exportar?${exportQuery}`} className="btn ghost" style={{ textDecoration: "none" }}>Exportar CSV</a>
      </form>
      <div className="tablewrap">
        <table>
          <thead>
            <tr>
              <Th k="nome" label="Técnico" /><th>WhatsApp</th><th>Plano</th><th>Status</th><th>Teste até</th>
              <Th k="clientes" label="Clientes" n /><Th k="visitas" label="Visitas" n /><Th k="msgs" label="Msgs" n />
              <Th k="tokens" label="Tokens" n /><Th k="custo" label="Custo IA" n /><Th k="erros" label="Erros" n />
              <Th k="pago" label="Pago" n /><Th k="pendente" label="Pendente" n /><Th k="atrasado" label="Atrasado" n />
              <th className="n" title="Receita estimada do mês: assinatura + comissão − custo de IA (− taxas, se configuradas)">Margem</th>
              <Th k="ultima" label="Última msg" />
            </tr>
          </thead>
          <tbody>
            {tenants.map((t) => {
              const m = moneyFor(t, cfg);
              return (
                <tr key={t.id}>
                  <td><Link href={`/admin/tenants/${t.id}`}>{t.nome}</Link></td>
                  <td>{phoneLabel(t.whatsapp_id)}</td>
                  <td><span className={`tag ${t.plano === "trial" ? "trial" : ""}`}>{t.plano}</span></td>
                  <td><span className={`tag ${t.status}`}>{t.status}</span></td>
                  <td>{t.plano === "trial" ? dateOnly(t.trial_ends_at) : "—"}</td>
                  <td className="n">{t.clients}</td>
                  <td className="n">{t.visits_month}</td>
                  <td className="n">{t.msgs_month}</td>
                  <td className="n">{int(t.tokens_month)}</td>
                  <td className="n">{usd(t.cost_month)}</td>
                  <td className="n" style={t.failed_month + t.tool_err_runs_month > 0 ? { color: "#b3261e" } : undefined}>{t.failed_month + t.tool_err_runs_month}</td>
                  <td className="n">{brl(t.paid_month)}</td>
                  <td className="n">{brl(t.pending)}</td>
                  <td className="n">{brl(t.overdue)}</td>
                  <td className="n" style={m.margin < 0 ? { color: "#b3261e" } : undefined}>{brl(m.margin)}</td>
                  <td>{dateTime(t.last_msg)}</td>
                </tr>
              );
            })}
            {tenants.length === 0 && (
              <tr><td colSpan={16} className="muted">{term || situacao ? "Nenhum técnico encontrado para esse filtro." : "Nenhum técnico cadastrado."}</td></tr>
            )}
          </tbody>
        </table>
      </div>
      <p className="row muted" style={{ margin: "16px 0", gap: 14 }}>
        {found.total === 0 ? "0 técnicos" : `${from}–${to} de ${found.total} técnico(s)`} · página {found.page} de {found.pages}
        {found.page > 1 && <Link href={href({ pagina: String(found.page - 1) })}>← anterior</Link>}
        {found.page < found.pages && <Link href={href({ pagina: String(found.page + 1) })}>próxima →</Link>}
      </p>
      <p className="muted">
        Visitas, mensagens, tokens, custo, erros, valor pago e margem: {month.label}. Pendente e atrasado: saldo atual. Margem = assinatura (se
        pagante) + comissão dos clientes − custo de IA{feesOn ? " − taxas do Stripe" : ""}, uma estimativa pelo preço do plano, não o que o Stripe liquidou.
        Erros = mensagens não processadas + execuções com erro de ferramenta. Saúde do WhatsApp: sempre as últimas 24 h.
      </p>
    </>
  );
}
