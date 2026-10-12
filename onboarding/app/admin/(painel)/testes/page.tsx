import Link from "next/link";

import { audit } from "@/lib/admin-audit";
import { requireAdmin } from "@/lib/admin-auth";
import { funnel, trialState, type TrialRow, type TrialState } from "@/lib/admin-funnel";
import { listTrials } from "@/lib/admin-insights";
import { dateOnly, dateTime, phoneLabel, usd } from "@/lib/format";

export const dynamic = "force-dynamic";

const STATE_LABEL: Record<TrialState, string> = { convertido: "convertido", ativo: "em teste", vencendo: "vencendo", vencido: "vencido" };
const STATE_TAG: Record<TrialState, string> = { convertido: "ativo", ativo: "trial", vencendo: "trial", vencido: "suspenso" };

const pct = (v: number | null) => (v === null ? "—" : `${Math.round(v * 100)}%`);

function daysLabel(t: TrialRow, now: Date): string {
  if (t.trial_converted_at || !t.trial_ends_at) return "—";
  const d = Math.ceil((t.trial_ends_at.getTime() - now.getTime()) / 86_400_000);
  return d >= 0 ? `${d} dia(s)` : `venceu há ${-d} dia(s)`;
}

function Table({ rows, now, title }: { rows: TrialRow[]; now: Date; title: string }) {
  return (
    <>
      <h2>{title} ({rows.length})</h2>
      <div className="tablewrap">
        <table>
          <thead><tr><th>Técnico</th><th>WhatsApp</th><th>Situação</th><th>Criado em</th><th>Prazo</th><th>Falta</th>
            <th className="n">Clientes</th><th className="n">Visitas</th><th className="n">Msgs</th><th className="n">Custo IA</th>
            <th>Última msg</th><th>Convertido em</th></tr></thead>
          <tbody>
            {rows.map((t) => {
              const state = trialState(t, now);
              return (
                <tr key={t.id}>
                  <td><Link href={`/admin/tenants/${t.id}`}>{t.nome}</Link></td>
                  <td>{phoneLabel(t.whatsapp_id)}</td>
                  <td><span className={`tag ${STATE_TAG[state]}`}>{STATE_LABEL[state]}</span></td>
                  <td>{dateOnly(t.created_at)}</td><td>{dateOnly(t.trial_ends_at)}</td><td>{daysLabel(t, now)}</td>
                  <td className="n">{t.clients}</td><td className="n">{t.visits}</td><td className="n">{t.msgs}</td>
                  <td className="n">{usd(t.cost_usd)}</td><td>{dateTime(t.last_msg)}</td><td>{dateOnly(t.trial_converted_at)}</td>
                </tr>
              );
            })}
            {rows.length === 0 && <tr><td colSpan={12} className="muted">Nenhum.</td></tr>}
          </tbody>
        </table>
      </div>
    </>
  );
}

export default async function Testes() {
  await requireAdmin();
  await audit("ver_testes", null);
  const now = new Date();
  const rows = await listTrials();
  const f = funnel(rows, now);
  const by = (states: TrialState[]) => rows.filter((r) => states.includes(trialState(r, now)));

  return (
    <>
      <h1>Funil de testes</h1>
      <p className="muted">
        Cada acesso de teste desde o início: quem está testando, quem está acabando, quem venceu sem assinar e quem converteu.
        O engajamento (clientes, visitas, mensagens) ajuda a decidir quem vale um contato antes do vencimento.
      </p>
      <div className="cards">
        <div className="card"><div className="k">Testes criados</div><div className="v">{f.total}</div></div>
        <div className="card"><div className="k">Em andamento</div><div className="v">{f.ativos + f.vencendo}</div>
          <div className="s">{f.vencendo} vencendo em até 7 dias</div></div>
        <div className="card"><div className="k">Convertidos</div><div className="v">{f.convertidos}</div>
          <div className="s">{f.diasAteConverter === null ? "—" : `${f.diasAteConverter.toLocaleString("pt-BR", { maximumFractionDigits: 1 })} dia(s) em média até assinar`}</div></div>
        <div className="card"><div className="k">Venceram sem assinar</div><div className="v">{f.vencidos}</div></div>
        <div className="card"><div className="k">Conversão</div><div className="v">{pct(f.taxaEncerrados)}</div>
          <div className="s">dos testes já encerrados ({f.convertidos + f.vencidos}) · {pct(f.taxaGeral)} sobre todos os criados</div></div>
      </div>
      <Table title="Acabando e em andamento" rows={by(["vencendo", "ativo"]).sort((a, b) => (a.trial_ends_at?.getTime() ?? 0) - (b.trial_ends_at?.getTime() ?? 0))} now={now} />
      <Table title="Venceram sem assinar" rows={by(["vencido"])} now={now} />
      <Table title="Convertidos em assinatura" rows={by(["convertido"])} now={now} />
    </>
  );
}
