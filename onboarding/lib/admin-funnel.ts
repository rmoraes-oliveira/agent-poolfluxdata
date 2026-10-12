// Funil dos acessos de teste: quem está testando, quem está acabando, quem venceu sem converter e
// quem virou assinante. Módulo puro (a consulta fica em admin-insights.ts) para ser testado sem banco.

export interface TrialRow {
  id: string;
  nome: string;
  whatsapp_id: string | null;
  plano: string;
  status: string;
  created_at: Date;
  trial_ends_at: Date | null;
  trial_converted_at: Date | null;
  clients: number;
  visits: number;
  msgs: number;
  cost_usd: number;
  last_msg: Date | null;
}

export type TrialState = "convertido" | "ativo" | "vencendo" | "vencido";
const DAY = 86_400_000;

/** convertido = virou assinatura; vencendo = ativo e acaba em até `soonDays`; vencido = passou do prazo
 *  (ou o scheduler já o suspendeu) sem converter. */
export function trialState(t: TrialRow, now: Date = new Date(), soonDays = 7): TrialState {
  if (t.trial_converted_at) return "convertido";
  const ends = t.trial_ends_at ? t.trial_ends_at.getTime() : null;
  if (t.status === "suspenso" || (ends !== null && ends <= now.getTime())) return "vencido";
  if (ends !== null && ends - now.getTime() <= soonDays * DAY) return "vencendo";
  return "ativo";
}

export interface Funnel {
  total: number;
  convertidos: number;
  ativos: number;
  vencendo: number;
  vencidos: number;
  /** convertidos / todos os testes já criados (testes em andamento ainda não tiveram a chance de converter). */
  taxaGeral: number | null;
  /** convertidos / (convertidos + vencidos): só os testes que já tiveram desfecho. */
  taxaEncerrados: number | null;
  /** Dias médios entre criar o acesso e assinar. */
  diasAteConverter: number | null;
}

export function funnel(rows: TrialRow[], now: Date = new Date()): Funnel {
  const count = { convertido: 0, ativo: 0, vencendo: 0, vencido: 0 };
  const days: number[] = [];
  for (const row of rows) {
    count[trialState(row, now)] += 1;
    if (row.trial_converted_at) days.push((row.trial_converted_at.getTime() - row.created_at.getTime()) / DAY);
  }
  const closed = count.convertido + count.vencido;
  return {
    total: rows.length,
    convertidos: count.convertido,
    ativos: count.ativo,
    vencendo: count.vencendo,
    vencidos: count.vencido,
    taxaGeral: rows.length ? count.convertido / rows.length : null,
    taxaEncerrados: closed ? count.convertido / closed : null,
    diasAteConverter: days.length ? days.reduce((a, b) => a + b, 0) / days.length : null,
  };
}
