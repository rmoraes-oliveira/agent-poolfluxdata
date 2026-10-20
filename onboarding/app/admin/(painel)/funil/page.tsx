import Link from "next/link";

import HBars from "../../HBars";
import { requireAdmin } from "@/lib/admin-auth";
import { funnel } from "@/lib/admin-funnel";
import { listTrials } from "@/lib/admin-insights";
import { getPool } from "@/lib/db";
import { int } from "@/lib/format";

import LeadsTab from "./LeadsTab";
import ProspectsTab from "./ProspectsTab";
import TrialsTab from "./TrialsTab";

export const dynamic = "force-dynamic";

const TABS = [
  { key: "prospeccao", label: "Prospecção" },
  { key: "interessados", label: "Interessados" },
  { key: "testes", label: "Testes" },
] as const;
type Tab = (typeof TABS)[number]["key"];

type Params = { aba?: string; ver?: string; q?: string; lote?: string; status?: string };

const pct = (a: number, b: number) => (b > 0 ? `${((a / b) * 100).toFixed(a / b < 0.1 ? 1 : 0)}%` : undefined);

export default async function Funil({ searchParams }: { searchParams: Promise<Params> }) {
  await requireAdmin();
  const sp = await searchParams;
  const aba: Tab = TABS.some((t) => t.key === sp.aba) ? (sp.aba as Tab) : "prospeccao";

  const pool = getPool();
  const [{ rows: [p] }, { rows: [l] }, trials] = await Promise.all([
    pool.query<{ total: number; abordados: number; responderam: number; saidas: number; a_tratar: number }>(
      `select count(*)::int as total, count(contacted_at)::int as abordados, count(replied_at)::int as responderam,
              count(opted_out_at)::int as saidas,
              count(*) filter (where replied_at is not null and not handled)::int as a_tratar
       from prospects`
    ),
    pool.query<{ total: number; novos: number }>(
      `select count(*)::int as total, count(*) filter (where status = 'novo')::int as novos from leads`
    ),
    listTrials(),
  ]);
  const f = funnel(trials);
  const geral = f.convertidos > 0 && p.abordados > 0 ? pct(f.convertidos, p.abordados) : undefined;

  const badge: Record<Tab, number> = { prospeccao: p.a_tratar, interessados: l.novos, testes: f.vencendo };

  return (
    <>
      <h1>Funil</h1>
      <p className="muted">
        Da prospecção à assinatura. As etapas vêm de fontes diferentes (um interessado não precisa ter sido prospectado),
        então a porcentagem só aparece onde uma etapa nasce da anterior.
      </p>

      <section className="sec">
        <div className="charts">
          <figure className="chart">
            <figcaption><span>Jornada completa</span><strong>{geral ? `${geral} dos abordados assinam` : "—"}</strong></figcaption>
            <HBars max={Math.max(p.total, 1)} items={[
              { k: "Prospects", n: p.total },
              { k: "Abordados", n: p.abordados, extra: pct(p.abordados, p.total) },
              { k: "Responderam", n: p.responderam, extra: pct(p.responderam, p.abordados) },
              { k: "Interessados", n: l.total, extra: "formulário /teste" },
              { k: "Testes criados", n: f.total, extra: pct(f.total, l.total) },
              { k: "Convertidos", n: f.convertidos, extra: pct(f.convertidos, f.total) },
            ]} />
          </figure>
          <div className="cards" style={{ alignContent: "start" }}>
            <div className="card"><div className="k">Respostas a tratar</div><div className="v">{p.a_tratar}</div>
              <div className="s">{p.saidas} pediram para sair</div></div>
            <div className="card"><div className="k">Interessados novos</div><div className="v">{l.novos}</div>
              <div className="s">aguardando avaliação</div></div>
            <div className="card"><div className="k">Testes vencendo</div><div className="v">{f.vencendo}</div>
              <div className="s">em até 7 dias · {int(f.ativos)} em teste</div></div>
          </div>
        </div>
      </section>

      <nav className="tabs" aria-label="Etapas do funil">
        {TABS.map((t) => (
          <Link key={t.key} href={`/admin/funil?aba=${t.key}`} className={t.key === aba ? "on" : undefined} aria-current={t.key === aba ? "page" : undefined}>
            {t.label}{badge[t.key] > 0 && <span className="badge">{badge[t.key]}</span>}
          </Link>
        ))}
      </nav>

      {aba === "prospeccao" && <ProspectsTab sp={{ ver: sp.ver, q: sp.q, lote: sp.lote }} />}
      {aba === "interessados" && <LeadsTab sp={{ status: sp.status, q: sp.q }} />}
      {aba === "testes" && <TrialsTab />}
    </>
  );
}
