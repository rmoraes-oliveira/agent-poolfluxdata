// Mês de referência dos números do painel (mensagens, tokens, custo, visitas, valor pago). O padrão é o
// MÊS ATUAL (do dia 1º até agora), no fuso de São Paulo, e ?mes=AAAA-MM navega para meses anteriores.
// O mês é decidido aqui; os limites exatos (início e fim) são calculados no SQL com
// make_timestamptz(..., 'America/Sao_Paulo'), para um evento de 22h30 do dia 31 não cair no mês seguinte
// só porque em UTC já é dia 1º.

const TZ = "America/Sao_Paulo";
const MONTHS = [
  "janeiro", "fevereiro", "março", "abril", "maio", "junho",
  "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
];
const FIRST_YEAR = 2024;

export interface MonthSel {
  year: number;
  month: number; // 1-12
  key: string; // "2026-10"
  label: string; // "outubro de 2026"
  isCurrent: boolean;
  prev: string | null;
  next: string | null; // null no mês atual: não existe mês futuro
}

const keyOf = (year: number, month: number) => `${year}-${String(month).padStart(2, "0")}`;

function currentYearMonth(now: Date): { year: number; month: number } {
  const [year, month] = now
    .toLocaleDateString("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit" })
    .split("-")
    .map(Number);
  return { year, month };
}

function shift(year: number, month: number, delta: number): { year: number; month: number } {
  const index = year * 12 + (month - 1) + delta;
  return { year: Math.floor(index / 12), month: (index % 12) + 1 };
}

/** Valor inválido, no futuro ou anterior a 2024 volta para o mês atual (não quebra a tela). */
export function parseMonth(raw: string | undefined, now: Date = new Date()): MonthSel {
  const cur = currentYearMonth(now);
  let { year, month } = cur;
  const match = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(raw ?? "");
  if (match) {
    const y = Number(match[1]);
    const m = Number(match[2]);
    const inRange = y >= FIRST_YEAR && y * 12 + m <= cur.year * 12 + cur.month;
    if (inRange) {
      year = y;
      month = m;
    }
  }
  const isCurrent = year === cur.year && month === cur.month;
  const prev = shift(year, month, -1);
  const next = shift(year, month, 1);
  return {
    year,
    month,
    key: keyOf(year, month),
    label: `${MONTHS[month - 1]} de ${year}`,
    isCurrent,
    prev: prev.year >= FIRST_YEAR ? keyOf(prev.year, prev.month) : null,
    next: isCurrent ? null : keyOf(next.year, next.month),
  };
}
