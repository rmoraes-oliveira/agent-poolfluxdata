import Link from "next/link";
import { notFound } from "next/navigation";

import { requireAdmin } from "@/lib/admin-auth";
import { moneyConfig, moneyFor, stripeFeesConfigured } from "@/lib/admin-money";
import { parseMonth } from "@/lib/admin-month";
import { getDailyUsage, getRecentCharges, getTenant, getUsageByGroup } from "@/lib/admin-queries";
import { brl, dateOnly, dateTime, int, phoneLabel, usd } from "@/lib/format";

import { extendTrial, setNotifyClients, setTenantStatus } from "../../../actions";
import MonthNav from "../../../MonthNav";
import Tabs from "./Tabs";

export const dynamic = "force-dynamic";

const PLATFORM_FEE = Number(process.env.PLATFORM_FEE_PERCENT ?? "7");

export default async function TenantPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ novo?: string; envio?: string; mes?: string }>;
}) {
  await requireAdmin();
  const { id } = await params;
  const { novo, envio, mes } = await searchParams;
  const month = parseMonth(mes);

  const tenant = await getTenant(id, month);
  if (!tenant) notFound();

  const [days, groups, charges] = await Promise.all([
    getDailyUsage(id, month),
    getUsageByGroup(id, month),
    getRecentCharges(id),
  ]);
  const maxTokens = Math.max(1, ...days.map((d) => d.tokens));
  const isTrial = tenant.plano === "trial";
  const cfg = moneyConfig();
  const money = moneyFor(tenant, cfg);
  const agentErrors = tenant.failed_month + tenant.tool_err_runs_month;
  const canToggle = tenant.status === "ativo" || tenant.status === "suspenso";

  return (
    <>
      <Tabs id={id} nome={tenant.nome} active="" />
      <h1>
        {tenant.nome}{" "}
        <span className={`tag ${tenant.status}`}>{tenant.status}</span>{" "}
        <span className={`tag ${isTrial ? "trial" : ""}`}>{tenant.plano}</span>
      </h1>

      {novo && envio === "1" && <div className="msg ok">Acesso criado e boas-vindas enviadas por WhatsApp.</div>}
      {novo && envio === "0" && (
        <div className="msg err">
          Acesso criado, mas a mensagem de boas-vindas não foi enviada (WAHA fora do ar ou número
          sem WhatsApp). Avise o técnico por outro canal.
        </div>
      )}

      <MonthNav month={month} basePath={`/admin/tenants/${id}`} />
      <div className="cards">
        <div className="card"><div className="k">WhatsApp</div><div className="v" style={{ fontSize: 16 }}>{phoneLabel(tenant.whatsapp_id)}</div>
          <div className="s">cadastrado em {dateOnly(tenant.created_at)}</div></div>
        <div className="card"><div className="k">Assinatura</div>
          <div className="v" style={{ fontSize: 16 }}>
            {isTrial ? `Teste até ${dateOnly(tenant.trial_ends_at)}` : tenant.stripe_subscription_id ? "Stripe ativa" : "Sem assinatura"}
          </div>
          <div className="s">{tenant.trial_converted_at ? `convertido do teste em ${dateOnly(tenant.trial_converted_at)} · ` : ""}{tenant.stripe_subscription_id ?? "—"}</div></div>
        <div className="card"><div className="k">Recebimento (Stripe Connect)</div>
          <div className="v" style={{ fontSize: 16 }}>{tenant.stripe_connect_ready ? "Habilitado" : "Não habilitado"}</div></div>
        <div className="card"><div className="k">Clientes ativos</div><div className="v">{tenant.clients}</div>
          <div className="s">{tenant.visits_month} visitas no mês</div></div>
        <div className="card"><div className="k">IA ({month.label})</div><div className="v">{int(tenant.tokens_month)} tokens</div>
          <div className="s">{usd(tenant.cost_month)} · {tenant.llm_runs_month} com IA · {tenant.commands_month} sem IA</div></div>
        <div className="card"><div className="k">Cobranças dos clientes</div>
          <div className="v">{brl(tenant.paid_month)}</div>
          <div className="s">pago no mês · pendente {brl(tenant.pending)} · atrasado {brl(tenant.overdue)}</div>
          <div className="s">comissão {PLATFORM_FEE}% ≈ {brl(tenant.paid_month * PLATFORM_FEE / 100)}</div></div>
        <div className="card" style={money.margin < 0 ? { borderColor: "#b3261e" } : undefined}>
          <div className="k">Margem estimada ({month.label})</div><div className="v">{brl(money.margin)}</div>
          <div className="s">assinatura {brl(money.subscription)} + comissão {brl(money.commission)} − IA {brl(money.aiCostBrl)}{stripeFeesConfigured(cfg) ? ` − taxas ${brl(money.stripeFees)}` : ""}</div>
          <div className="s">{money.paying ? "pagante" : "sem assinatura paga neste mês (teste, suspenso ou sem Stripe)"}</div></div>
        <div className="card" style={agentErrors > 0 ? { borderColor: "#b3261e" } : undefined}>
          <div className="k">Erros do agente ({month.label})</div><div className="v">{agentErrors}</div>
          <div className="s">{tenant.failed_month} não processada(s) · {tenant.tool_err_runs_month} com erro de ferramenta · média {(tenant.avg_ms_month / 1000).toFixed(1).replace(".", ",")} s</div>
          <div className="s"><Link href={`/admin/tenants/${id}/execucoes?erros=1`}>ver as execuções com erro</Link></div></div>
      </div>

      {tenant.admin_note && (<><h2>Anotação</h2><p>{tenant.admin_note}</p></>)}

      <h2>Ações</h2>
      <div className="row">
        {isTrial && (
          <form action={extendTrial} className="row">
            <input type="hidden" name="tenantId" value={tenant.id} />
            <label>Estender teste (dias)
              <input name="dias" type="number" min={1} max={90} defaultValue={7} style={{ width: 90 }} />
            </label>
            <button className="btn" type="submit">Estender{tenant.status === "suspenso" ? " e reativar" : ""}</button>
          </form>
        )}
        {canToggle && (
          <form action={setTenantStatus}>
            <input type="hidden" name="tenantId" value={tenant.id} />
            <input type="hidden" name="status" value={tenant.status === "ativo" ? "suspenso" : "ativo"} />
            <button className={`btn ${tenant.status === "ativo" ? "danger" : ""}`} type="submit">
              {tenant.status === "ativo" ? "Suspender acesso" : "Reativar acesso"}
            </button>
          </form>
        )}
      </div>
      <form action={setNotifyClients} className="row" style={{ marginTop: 10 }}>
        <input type="hidden" name="tenantId" value={tenant.id} />
        <input type="hidden" name="enable" value={tenant.notify_clients ? "0" : "1"} />
        <span>Mensagens do assistente aos clientes finais dele: <strong>{tenant.notify_clients ? "ligadas" : "desligadas"}</strong></span>
        <button className="btn ghost" type="submit">{tenant.notify_clients ? "Desligar" : "Ligar"}</button>
      </form>
      {!isTrial && tenant.stripe_subscription_id && (
        <p className="muted">Suspender aqui bloqueia o agente, mas não cancela a assinatura no Stripe.</p>
      )}

      <h2>Uso por tipo de pedido — {month.label}</h2>
      <div className="tablewrap">
        <table>
          <thead><tr><th>Grupo de ferramentas</th><th className="n">Execuções</th><th className="n">Tokens</th><th className="n">Custo</th></tr></thead>
          <tbody>
            {groups.map((g) => (
              <tr key={g.tool_group}><td>{g.tool_group}</td><td className="n">{g.runs}</td>
                <td className="n">{int(g.tokens)}</td><td className="n">{usd(g.cost)}</td></tr>
            ))}
            {groups.length === 0 && <tr><td colSpan={4} className="muted">Sem uso de IA no período.</td></tr>}
          </tbody>
        </table>
      </div>

      <h2>Uso por dia — {month.label}</h2>
      <div className="tablewrap">
        <table>
          <thead><tr><th>Dia</th><th className="n">Msgs</th><th className="n">Com IA</th><th className="n">Sem IA</th>
            <th className="n">Tokens</th><th className="n">Custo</th><th></th></tr></thead>
          <tbody>
            {days.map((d) => (
              <tr key={d.day}>
                <td>{d.day}</td><td className="n">{d.msgs}</td><td className="n">{d.llm_runs}</td>
                <td className="n">{d.commands}</td><td className="n">{int(d.tokens)}</td>
                <td className="n">{usd(d.cost)}</td>
                <td><span className="bar-cell" style={{ width: `${Math.round((d.tokens / maxTokens) * 160)}px` }} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h2>Últimas cobranças dos clientes dele</h2>
      <div className="tablewrap">
        <table>
          <thead><tr><th>Cliente</th><th className="n">Valor</th><th>Status</th><th>Vencimento</th><th>Pago em</th><th>Forma</th></tr></thead>
          <tbody>
            {charges.map((c) => (
              <tr key={c.id}><td>{c.client}</td><td className="n">{brl(c.amount)}</td>
                <td>{c.status}</td><td>{dateOnly(c.due_date)}</td><td>{dateTime(c.paid_at)}</td>
                <td>{c.payment_method ?? "—"}</td></tr>
            ))}
            {charges.length === 0 && <tr><td colSpan={6} className="muted">Nenhuma cobrança.</td></tr>}
          </tbody>
        </table>
      </div>
    </>
  );
}
