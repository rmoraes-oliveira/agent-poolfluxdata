import Link from "next/link";

import ColumnChart from "../../ColumnChart";
import HBars from "../../HBars";
import { audit } from "@/lib/admin-audit";
import { requireAdmin } from "@/lib/admin-auth";
import { funnel, trialState, type TrialRow, type TrialState } from "@/lib/admin-funnel";
import { listTrials } from "@/lib/admin-insights";
import { dateOnly, dateTime, int, phoneLabel, usd } from "@/lib/format";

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
      <h2 className="sec">{title} <span className="muted sub">· {rows.length}</span></h2>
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
                  <td className="n">{t.clients}</td><td className="n">{t.visits}</td><td className="n">{t.msgs === 0 && !t.trial_converted_at ? <span className="tag">sem uso</span> : t.msgs}</td>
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

const DAY = 86_400_000;

export default async function TrialsTab() {
  await requireAdmin();
  await audit("ver_testes", null);
  const now = new Date();
  const rows = await listTrials();
  const f = funnel(rows, now);
  const by = (states: TrialState[]) => rows.filter((r) => states.includes(trialState(r, now)));

  // Testes criados por dia (últimos 30 dias, fuso de São Paulo).
  const dayKey = (d: Date) => d.toLocaleDateString("en-CA", { timeZone: "America/Sao_Paulo" });
  const counts = new Map<string, number>();
  for (const r of rows) counts.set(dayKey(r.created_at), (counts.get(dayKey(r.created_at)) ?? 0) + 1);
  const perDay = Array.from({ length: 30 }, (_, i) => {
    const d = new Date(now.getTime() - (29 - i) * DAY);
    const [, m, dd] = dayKey(d).split("-");
    return { label: `${dd}/${m}`, value: counts.get(dayKey(d)) ?? 0 };
  });

  const ongoing = by(["vencendo", "ativo"]);
  const unused = ongoing.filter((t) => t.msgs === 0).length;

  return (
    <>
      <p className="muted">
        Cada acesso de teste desde o início: quem está testando, quem está acabando, quem venceu sem assinar e quem converteu.
        O engajamento (clientes, visitas, mensagens) ajuda a decidir quem vale um contato antes do vencimento.
      </p>

      <section className="sec">
        <h2>Panorama</h2>
        <div className="charts">
          <figure className="chart">
            <figcaption><span>Situação dos testes</span><strong>{f.total}</strong></figcaption>
            <HBars max={Math.max(f.total, 1)} items={[
              { k: "Em teste", n: f.ativos }, { k: "Vencendo (7 dias)", n: f.vencendo },
              { k: "Venceram sem assinar", n: f.vencidos }, { k: "Convertidos", n: f.convertidos },
            ]} />
          </figure>
          <ColumnChart title="Testes criados por dia (30 dias)" data={perDay} format={(v) => int(Math.round(v))} />
        </div>
      </section>

      <section className="sec">
        <h2>Números</h2>
        <div className="cards">
          <div className="card"><div className="k">Testes criados</div><div className="v">{f.total}</div></div>
          <div className="card"><div className="k">Em andamento</div><div className="v">{f.ativos + f.vencendo}</div>
            <div className="s">{f.vencendo} vencendo em até 7 dias{unused > 0 ? ` · ${unused} sem nenhum uso` : ""}</div></div>
          <div className="card"><div className="k">Convertidos</div><div className="v">{f.convertidos}</div>
            <div className="s">{f.diasAteConverter === null ? "—" : `${f.diasAteConverter.toLocaleString("pt-BR", { maximumFractionDigits: 1 })} dia(s) em média até assinar`}</div></div>
          <div className="card"><div className="k">Venceram sem assinar</div><div className="v">{f.vencidos}</div></div>
          <div className="card"><div className="k">Conversão</div><div className="v">{pct(f.taxaEncerrados)}</div>
            <div className="s">dos testes já encerrados ({f.convertidos + f.vencidos}) · {pct(f.taxaGeral)} sobre todos os criados</div></div>
        </div>
      </section>

      <Table title="Acabando e em andamento" rows={ongoing.sort((a, b) => (a.trial_ends_at?.getTime() ?? 0) - (b.trial_ends_at?.getTime() ?? 0))} now={now} />
      <Table title="Venceram sem assinar" rows={by(["vencido"])} now={now} />
      <Table title="Convertidos em assinatura" rows={by(["convertido"])} now={now} />
    </>
  );
}
