import { NextRequest, NextResponse } from "next/server";

import { audit } from "@/lib/admin-audit";
import { isAdmin } from "@/lib/admin-auth";
import { listProblemsOfMonth } from "@/lib/admin-data";
import { toCsv } from "@/lib/admin-csv";
import { moneyConfig, moneyFor } from "@/lib/admin-money";
import { parseMonth } from "@/lib/admin-month";
import { ORDER_KEYS, SITUACAO_OPTIONS, searchTenants } from "@/lib/admin-queries";

export const dynamic = "force-dynamic";

// Exportação em CSV (Excel/Planilhas em português: ";" e decimal com vírgula). Contém telefones dos técnicos,
// então exige sessão de admin e cada exportação fica na auditoria.
export async function GET(req: NextRequest) {
  if (!(await isAdmin())) return new NextResponse("não autorizado", { status: 401 });

  const p = req.nextUrl.searchParams;
  const tipo = p.get("tipo") ?? "tecnicos";
  const month = parseMonth(p.get("mes") ?? undefined);
  const headers = {
    "content-type": "text/csv; charset=utf-8",
    "cache-control": "private, no-store",
    "x-content-type-options": "nosniff",
  };

  if (tipo === "erros") {
    const rows = await listProblemsOfMonth(month.year, month.month);
    await audit("exportar_erros", null, `${month.key}: ${rows.length} linha(s)`);
    const csv = toCsv(
      ["Quando", "Técnico", "Tipo", "Status", "Grupo", "Ferramentas", "Erros de ferramenta", "Duração (s)", "Erro"],
      rows.map((r) => [
        r.created_at, r.tenant_nome, r.kind, r.status, r.tool_group, (r.tools ?? []).join(" > "),
        r.tool_errors, r.duration_ms ? r.duration_ms / 1000 : null, r.error,
      ])
    );
    return new NextResponse(csv, { headers: { ...headers, "content-disposition": `attachment; filename="erros-agente-${month.key}.csv"` } });
  }

  const situacaoRaw = p.get("situacao") ?? "";
  const orderRaw = p.get("ordem") ?? "";
  const found = await searchTenants({
    q: (p.get("q") ?? "").trim().slice(0, 60),
    page: 1,
    month,
    situacao: SITUACAO_OPTIONS.some(([k]) => k === situacaoRaw) ? situacaoRaw : "",
    order: ORDER_KEYS.includes(orderRaw) ? orderRaw : "",
    dir: p.get("dir") === "asc" ? "asc" : "desc",
    all: true,
  });
  const cfg = moneyConfig();
  await audit("exportar_tecnicos", null, `${month.key}: ${found.rows.length} técnico(s)`);
  const csv = toCsv(
    [
      "Técnico", "WhatsApp", "Plano", "Status", "Teste até", "Clientes ativos", "Visitas", "Mensagens recebidas",
      "Execuções com IA", "Comandos sem IA", "Tokens", "Custo IA (US$)", "Execuções não processadas",
      "Execuções com erro de ferramenta", "Pago pelos clientes (R$)", "Cobranças pagas", "Pendente (R$)", "Atrasado (R$)",
      "Receita de assinatura (R$)", "Comissão (R$)", "Custo IA (R$)", "Taxas estimadas (R$)", "Margem estimada (R$)",
      "Mensagens aos clientes ligadas", "Última mensagem", "Mês de referência",
    ],
    found.rows.map((t) => {
      const m = moneyFor(t, cfg);
      return [
        t.nome, (t.whatsapp_id ?? "").replace("@c.us", ""), t.plano, t.status, t.plano === "trial" ? t.trial_ends_at : null,
        t.clients, t.visits_month, t.msgs_month, t.llm_runs_month, t.commands_month, t.tokens_month, t.cost_month,
        t.failed_month, t.tool_err_runs_month, t.paid_month, t.paid_count_month, t.pending, t.overdue,
        m.subscription, m.commission, m.aiCostBrl, m.stripeFees, m.margin, t.notify_clients, t.last_msg, month.key,
      ];
    })
  );
  return new NextResponse(csv, { headers: { ...headers, "content-disposition": `attachment; filename="tecnicos-${month.key}.csv"` } });
}
