import Link from "next/link";
import { notFound } from "next/navigation";

import { audit } from "@/lib/admin-audit";
import { requireAdmin } from "@/lib/admin-auth";
import { listRuns, parsePage } from "@/lib/admin-data";
import { getTenant } from "@/lib/admin-queries";
import { dateTime, int, usd } from "@/lib/format";

import Tabs from "../Tabs";

export const dynamic = "force-dynamic";

const STATUS_LABEL: Record<string, string> = { ok: "ok", tool_error: "erro de ferramenta", failed: "não processada" };

export default async function Execucoes({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ erros?: string; pagina?: string }>;
}) {
  await requireAdmin();
  const { id } = await params;
  const { erros, pagina } = await searchParams;
  const tenant = await getTenant(id);
  if (!tenant) notFound();

  const onlyProblems = erros === "1";
  const current = parsePage(pagina);
  const runs = await listRuns(id, onlyProblems, current);
  await audit("ver_execucoes", id, `${onlyProblems ? "so erros " : ""}pagina=${current}`);
  const href = (p: number, e = onlyProblems) => `/admin/tenants/${id}/execucoes?${new URLSearchParams({ ...(e ? { erros: "1" } : {}), pagina: String(p) })}`;

  return (
    <>
      <Tabs id={id} nome={tenant.nome} active="execucoes" />
      <h1>Execuções do agente ({runs.total})</h1>
      <p className="muted">
        O que o agente fez em cada mensagem: ferramentas chamadas (só os nomes; os argumentos nunca são gravados),
        duração e erros. “Sem IA” são comandos respondidos direto do banco.
      </p>
      <p className="row">
        <Link href={href(1, false)} style={!onlyProblems ? { fontWeight: 700, textDecoration: "underline" } : undefined}>Todas</Link>
        <Link href={href(1, true)} style={onlyProblems ? { fontWeight: 700, textDecoration: "underline" } : undefined}>Só com erro</Link>
      </p>
      <div className="tablewrap">
        <table>
          <thead><tr><th>Quando</th><th>Tipo</th><th>Grupo</th><th>Ferramentas chamadas</th><th className="n">Tokens</th>
            <th className="n">Custo</th><th className="n">Duração</th><th>Status</th><th>Erro</th></tr></thead>
          <tbody>
            {runs.rows.map((r) => (
              <tr key={r.id}>
                <td>{dateTime(r.created_at)}</td>
                <td>{r.kind === "llm" ? "IA" : r.kind === "command" ? "sem IA" : "falha"}</td>
                <td>{r.tool_group ?? "—"}</td>
                <td style={{ whiteSpace: "normal", maxWidth: 260 }}>{r.tools && r.tools.length ? r.tools.join(" → ") : "—"}</td>
                <td className="n">{r.tokens ? int(r.tokens) : "—"}</td>
                <td className="n">{r.cost_usd ? usd(r.cost_usd) : "—"}</td>
                <td className="n">{r.duration_ms ? `${(r.duration_ms / 1000).toFixed(1).replace(".", ",")} s` : "—"}</td>
                <td><span className={`tag ${r.status === "ok" ? "ativo" : "suspenso"}`}>{STATUS_LABEL[r.status] ?? r.status}</span></td>
                <td style={{ whiteSpace: "normal", maxWidth: 320 }}>{r.error ?? "—"}</td>
              </tr>
            ))}
            {runs.rows.length === 0 && <tr><td colSpan={9} className="muted">{onlyProblems ? "Nenhuma execução com erro. ✅" : "Nenhuma execução registrada ainda."}</td></tr>}
          </tbody>
        </table>
      </div>
      <p className="row muted">
        Página {runs.page} de {runs.pages}
        {runs.page > 1 && <Link href={href(runs.page - 1)}>← mais recentes</Link>}
        {runs.page < runs.pages && <Link href={href(runs.page + 1)}>mais antigas →</Link>}
      </p>
    </>
  );
}
