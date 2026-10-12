import Link from "next/link";

import { listAudit } from "@/lib/admin-audit";
import { requireAdmin } from "@/lib/admin-auth";
import { dateTime } from "@/lib/format";

export const dynamic = "force-dynamic";

const LABELS: Record<string, string> = {
  ver_clientes: "Viu clientes",
  ver_piscinas: "Viu piscinas",
  ver_visitas: "Viu visitas",
  ver_cobrancas: "Viu cobranças",
  ver_conversas: "Leu conversas",
  ver_foto: "Abriu foto",
  ver_execucoes: "Viu execuções do agente",
  ver_testes: "Viu o funil de testes",
  exportar_tecnicos: "Exportou a lista de técnicos (CSV)",
  exportar_erros: "Exportou os erros do agente (CSV)",
  criar_teste: "Criou acesso de teste",
  estender_teste: "Estendeu teste",
  suspender: "Suspendeu acesso",
  reativar: "Reativou acesso",
  ligar_notificacoes: "Ligou mensagens aos clientes do técnico",
  desligar_notificacoes: "Desligou mensagens aos clientes do técnico",
  login_ok: "Login",
  login_falha: "Login com senha errada",
};

export default async function Auditoria() {
  await requireAdmin();
  const rows = await listAudit();
  return (
    <>
      <h1>Auditoria do painel</h1>
      <p className="muted">Últimos {rows.length} registros. Cada consulta aos dados de um técnico e cada ação fica aqui.</p>
      <div className="tablewrap">
        <table>
          <thead><tr><th>Quando</th><th>Ação</th><th>Técnico</th><th>Detalhe</th><th>Origem</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>{dateTime(r.created_at)}</td>
                <td>{LABELS[r.action] ?? r.action}</td>
                <td>{r.tenant_id ? <Link href={`/admin/tenants/${r.tenant_id}`}>{r.tenant_nome}</Link> : (r.tenant_nome ?? "—")}</td>
                <td>{r.detail ?? "—"}</td><td>{r.origin ?? "—"}</td>
              </tr>
            ))}
            {rows.length === 0 && <tr><td colSpan={5} className="muted">Sem registros.</td></tr>}
          </tbody>
        </table>
      </div>
    </>
  );
}
