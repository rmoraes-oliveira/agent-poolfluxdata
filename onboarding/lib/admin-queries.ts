import { type MonthSel, parseMonth } from "@/lib/admin-month";
import { getPool } from "@/lib/db";

// Consultas do painel admin. Leem todos os tenants de uma vez: a conexão é a do
// dono do banco, que não é afetado pelas policies de RLS (elas só valem para o
// worker, que define app.tenant_id). `llm_usage` não tem RLS por ser dado da plataforma.

export interface TenantRow {
  id: string;
  nome: string;
  plano: string;
  status: string;
  trial_ends_at: Date | null;
  trial_converted_at: Date | null;
  notify_clients: boolean;
  created_at: Date;
  stripe_subscription_id: string | null;
  stripe_connect_ready: boolean;
  whatsapp_id: string | null;
  admin_note: string | null;
  clients: number;
  visits_month: number;
  msgs_month: number;
  llm_runs_month: number;
  commands_month: number;
  tokens_month: number;
  cost_month: number;
  paid_month: number;
  paid_count_month: number;
  failed_month: number;
  tool_err_runs_month: number;
  avg_ms_month: number;
  pending: number;
  overdue: number;
  last_msg: Date | null;
}

// Janela do mês escolhido (lib/admin-month.ts), no fuso de São Paulo. `y` e `m` são os NÚMEROS dos
// parâmetros do SQL que levam o ano e o mês ($2 e $3, por exemplo).
const monthStart = (y: number, m: number) =>
  `make_timestamptz($${y}::int, $${m}::int, 1, 0, 0, 0, 'America/Sao_Paulo')`;
const monthEnd = (y: number, m: number) =>
  `make_timestamptz($${y}::int + ($${m}::int / 12), ($${m}::int % 12) + 1, 1, 0, 0, 0, 'America/Sao_Paulo')`;
const inMonth = (col: string, y: number, m: number) =>
  `${col} >= ${monthStart(y, m)} and ${col} < ${monthEnd(y, m)}`;

const TENANTS_SQL = `
  with
  msgs as (
    select tenant_id,
           count(*) filter (where direction = 'in' and ${inMonth("created_at", 2, 3)}) as msgs_month,
           max(created_at) filter (where direction = 'in') as last_msg
    from messages where tenant_id = any($1::uuid[]) group by tenant_id),
  ia as (
    select tenant_id,
           count(*) filter (where kind = 'llm' and ${inMonth("created_at", 2, 3)}) as llm_runs_month,
           count(*) filter (where kind = 'command' and ${inMonth("created_at", 2, 3)}) as commands_month,
           coalesce(sum(input_tokens + output_tokens) filter (where ${inMonth("created_at", 2, 3)}), 0) as tokens_month,
           coalesce(sum(cost_usd) filter (where ${inMonth("created_at", 2, 3)}), 0) as cost_month,
           count(*) filter (where kind = 'failure' and ${inMonth("created_at", 2, 3)}) as failed_month,
           count(*) filter (where kind = 'llm' and status = 'tool_error' and ${inMonth("created_at", 2, 3)}) as tool_err_runs_month,
           coalesce(avg(duration_ms) filter (where kind = 'llm' and ${inMonth("created_at", 2, 3)}), 0) as avg_ms_month
    from llm_usage where tenant_id = any($1::uuid[]) group by tenant_id),
  cli as (
    select tenant_id, count(*) filter (where active) as clients from clients
    where tenant_id = any($1::uuid[]) group by tenant_id),
  vis as (
    select tenant_id,
           count(*) filter (where status = 'completed' and ${inMonth("visit_date", 2, 3)}) as visits_month
    from visits where tenant_id = any($1::uuid[]) group by tenant_id),
  chg as (
    select tenant_id,
           coalesce(sum(amount) filter (where status = 'paid' and ${inMonth("paid_at", 2, 3)}), 0) as paid_month,
           count(*) filter (where status = 'paid' and ${inMonth("paid_at", 2, 3)}) as paid_count_month,
           coalesce(sum(amount) filter (where status = 'pending'), 0) as pending,
           coalesce(sum(amount) filter (where status = 'overdue'), 0) as overdue
    from charges where tenant_id = any($1::uuid[]) group by tenant_id)
  select t.id, t.nome, t.plano, t.status, t.trial_ends_at, t.trial_converted_at, t.notify_clients, t.created_at, t.admin_note,
         t.stripe_subscription_id, t.stripe_connect_ready,
         (select whatsapp_id from tenant_phones where tenant_id = t.id
          order by is_primary desc, created_at limit 1) as whatsapp_id,
         coalesce(cli.clients, 0)::int as clients,
         coalesce(vis.visits_month, 0)::int as visits_month,
         coalesce(msgs.msgs_month, 0)::int as msgs_month,
         coalesce(ia.llm_runs_month, 0)::int as llm_runs_month,
         coalesce(ia.commands_month, 0)::int as commands_month,
         coalesce(ia.tokens_month, 0)::bigint as tokens_month,
         coalesce(ia.cost_month, 0)::float8 as cost_month,
         coalesce(chg.paid_month, 0)::float8 as paid_month,
         coalesce(chg.paid_count_month, 0)::int as paid_count_month,
         coalesce(ia.failed_month, 0)::int as failed_month,
         coalesce(ia.tool_err_runs_month, 0)::int as tool_err_runs_month,
         coalesce(ia.avg_ms_month, 0)::float8 as avg_ms_month,
         coalesce(chg.pending, 0)::float8 as pending,
         coalesce(chg.overdue, 0)::float8 as overdue,
         msgs.last_msg
  from tenants t
  left join msgs on msgs.tenant_id = t.id
  left join ia on ia.tenant_id = t.id
  left join cli on cli.tenant_id = t.id
  left join vis on vis.tenant_id = t.id
  left join chg on chg.tenant_id = t.id
  where t.id = any($1::uuid[])`;

function num(row: TenantRow): TenantRow {
  // bigint/numeric chegam como string do driver: normaliza o que a tela soma.
  return { ...row, tokens_month: Number(row.tokens_month) };
}

export const TENANTS_PAGE_SIZE = 25;
const EXPORT_LIMIT = 5000;

export interface TenantPage {
  rows: TenantRow[];
  total: number;
  page: number;
  pages: number;
}

// Sem extensão unaccent: dobra os acentos do português dos dois lados da comparação.
const ACCENTED = "áàâãäéèêëíìîïóòôõöúùûüçñ";
const PLAIN = "aaaaaeeeeiiiiooooouuuucn";
const fold = (expr: string) => `translate(lower(${expr}), '${ACCENTED}', '${PLAIN}')`;

// Situações do filtro da lista. Cada uma é uma condição sobre `t` (tenants); a lista fixa é também a
// lista branca: o que vier da URL só vale se for uma destas chaves.
const SITUACOES: Record<string, { label: string; sql: string }> = {
  ativos: { label: "Ativos", sql: "t.status = 'ativo'" },
  pagantes: {
    label: "Pagantes",
    sql: "t.status = 'ativo' and t.plano <> 'trial' and t.stripe_subscription_id is not null",
  },
  teste: { label: "Em teste", sql: "t.plano = 'trial' and t.status = 'ativo'" },
  teste_vencendo: {
    label: "Teste vencendo (7 dias)",
    sql: "t.plano = 'trial' and t.status = 'ativo' and t.trial_ends_at <= now() + interval '7 days'",
  },
  suspensos: { label: "Suspensos", sql: "t.status = 'suspenso'" },
  atrasados: {
    label: "Com cobrança atrasada",
    sql: "exists (select 1 from charges c where c.tenant_id = t.id and c.status = 'overdue')",
  },
  sem_atividade: {
    label: "Sem atividade (7 dias)",
    sql: `t.status = 'ativo' and not exists (select 1 from messages m
          where m.tenant_id = t.id and m.direction = 'in' and m.created_at > now() - interval '7 days')`,
  },
};
export const SITUACAO_OPTIONS: [string, string][] = Object.entries(SITUACOES).map(([key, v]) => [key, v.label]);

// Colunas ordenáveis (lista branca). Cada uma devolve a expressão SQL da métrica do tenant `t`;
// y e m são os números dos parâmetros que levam o ano e o mês.
const ORDERS: Record<string, (y: number, m: number) => string> = {
  nome: () => "t.nome",
  criado: () => "t.created_at",
  ultima: () => "(select max(m.created_at) from messages m where m.tenant_id = t.id and m.direction = 'in')",
  clientes: () => "(select count(*) from clients c where c.tenant_id = t.id and c.active)",
  visitas: (y, m) =>
    `(select count(*) from visits v where v.tenant_id = t.id and v.status = 'completed' and ${inMonth("v.visit_date", y, m)})`,
  msgs: (y, m) =>
    `(select count(*) from messages x where x.tenant_id = t.id and x.direction = 'in' and ${inMonth("x.created_at", y, m)})`,
  tokens: (y, m) =>
    `(select coalesce(sum(u.input_tokens + u.output_tokens), 0) from llm_usage u where u.tenant_id = t.id and ${inMonth("u.created_at", y, m)})`,
  custo: (y, m) =>
    `(select coalesce(sum(u.cost_usd), 0) from llm_usage u where u.tenant_id = t.id and ${inMonth("u.created_at", y, m)})`,
  erros: (y, m) =>
    `(select count(*) from llm_usage u where u.tenant_id = t.id and u.status <> 'ok' and ${inMonth("u.created_at", y, m)})`,
  pago: (y, m) =>
    `(select coalesce(sum(c.amount), 0) from charges c where c.tenant_id = t.id and c.status = 'paid' and ${inMonth("c.paid_at", y, m)})`,
  pendente: () => "(select coalesce(sum(c.amount), 0) from charges c where c.tenant_id = t.id and c.status = 'pending')",
  atrasado: () => "(select coalesce(sum(c.amount), 0) from charges c where c.tenant_id = t.id and c.status = 'overdue')",
};
export const ORDER_KEYS = Object.keys(ORDERS);

export interface TenantSearch {
  q: string;
  page: number;
  month: MonthSel;
  situacao?: string;
  order?: string;
  dir?: string;
  /** Sem página: devolve até 5.000 técnicos (exportação). */
  all?: boolean;
}

function buildWhere(q: string, situacao: string | undefined, params: unknown[]): string {
  const conds: string[] = [];
  const term = q.trim().slice(0, 60);
  if (term) {
    const digits = term.replace(/\D/g, "");
    params.push(term.replace(/[\\%_]/g, "\\$&"));
    const byName = `${fold("t.nome")} like '%' || ${fold(`$${params.length}`)} || '%'`;
    if (digits.length >= 3) {
      params.push(digits);
      conds.push(
        `(${byName} or exists (select 1 from tenant_phones tp where tp.tenant_id = t.id and tp.whatsapp_id like '%' || $${params.length} || '%'))`
      );
    } else {
      conds.push(`(${byName})`);
    }
  }
  const sit = situacao ? SITUACOES[situacao] : undefined;
  if (sit) conds.push(`(${sit.sql})`);
  return conds.length ? `where ${conds.join(" and ")}` : "";
}

/**
 * Técnicos com busca, filtro de situação, ordenação e paginação no servidor. `q` casa com o nome
 * (sem diferenciar maiúsculas nem acentos) ou, se tiver 3+ dígitos, com o celular em qualquer formato
 * ("(19) 97411-1573", "19974111573", "+55 19 97411-1573"). Coringas do LIKE valem como texto. Situação
 * e coluna de ordenação só aceitam chaves das listas brancas acima.
 */
export async function searchTenants(opts: TenantSearch): Promise<TenantPage> {
  const { month } = opts;
  const params: unknown[] = [];
  const where = buildWhere(opts.q, opts.situacao, params);

  const { rows: count } = await getPool().query(`select count(*)::int as n from tenants t ${where}`, params);
  const total: number = count[0].n;
  const size = opts.all ? EXPORT_LIMIT : TENANTS_PAGE_SIZE;
  const pages = opts.all ? 1 : Math.max(1, Math.ceil(total / TENANTS_PAGE_SIZE));
  const current = opts.all ? 1 : Math.min(Math.max(1, opts.page), pages);

  // 1º passo: só os ids da página, na ordem pedida (padrão: ativos primeiro, depois quem falou por último).
  const sortKey = opts.order && ORDERS[opts.order] ? opts.order : null;
  let orderBy = `(t.status = 'ativo') desc, ${ORDERS.ultima(0, 0)} desc nulls last, t.created_at desc, t.id`;
  const idParams = [...params];
  if (sortKey) {
    // Ano e mês só viram parâmetros se a coluna depende do mês: o Postgres recusa parâmetros que a
    // consulta não referencia ("bind message supplies N parameters, but ... requires M").
    const y = idParams.length + 1;
    const expr = ORDERS[sortKey](y, y + 1);
    if (expr.includes(`$${y}`)) idParams.push(month.year, month.month);
    orderBy = `${expr} ${opts.dir === "asc" ? "asc" : "desc"} nulls last, t.nome, t.id`;
  }
  const { rows: idRows } = await getPool().query(
    `select t.id from tenants t ${where} order by ${orderBy} limit ${size} offset ${(current - 1) * size}`,
    idParams
  );
  const ids: string[] = idRows.map((r) => r.id);
  if (ids.length === 0) return { rows: [], total, page: current, pages };

  // 2º passo: as métricas só desses ids, mantendo a ordem do 1º passo.
  const { rows } = await getPool().query(`${TENANTS_SQL} order by array_position($1::uuid[], t.id)`, [ids, month.year, month.month]);
  return { rows: rows.map(num), total, page: current, pages };
}

/** Quantos técnicos há em cada situação (as "etiquetas" com contagem acima da lista). */
export async function getSituacaoCounts(): Promise<Record<string, number>> {
  const cols = Object.entries(SITUACOES)
    .map(([key, v]) => `count(*) filter (where ${v.sql})::int as "${key}"`)
    .join(",\n      ");
  const { rows } = await getPool().query(`select count(*)::int as total,\n      ${cols}\n    from tenants t`);
  return rows[0];
}

export async function getTenant(id: string, month: MonthSel = parseMonth(undefined)): Promise<TenantRow | null> {
  if (!/^[0-9a-f-]{36}$/i.test(id)) return null;
  const { rows } = await getPool().query(TENANTS_SQL, [[id], month.year, month.month]);
  return rows[0] ? num(rows[0]) : null;
}

export interface Summary {
  tenants_total: number;
  active: number;
  trials: number;
  trials_ever: number;
  trials_converted: number;
  paying: number;
  msgs_month: number;
  llm_runs_month: number;
  commands_month: number;
  tokens_month: number;
  cost_month: number;
  paid_month: number;
  paid_count_month: number;
  failed_month: number;
  tool_err_runs_month: number;
  avg_ms_month: number;
}

export async function getSummary(month: MonthSel): Promise<Summary> {
  const { rows } = await getPool().query(`
    select
      (select count(*) from tenants)::int as tenants_total,
      (select count(*) from tenants where status = 'ativo')::int as active,
      (select count(*) from tenants where plano = 'trial' and status = 'ativo')::int as trials,
      (select count(*) from tenants
        where plano = 'trial' or trial_converted_at is not null)::int as trials_ever,
      (select count(*) from tenants where trial_converted_at is not null)::int as trials_converted,
      (select count(*) from tenants where status = 'ativo' and plano <> 'trial'
                                      and stripe_subscription_id is not null)::int as paying,
      (select count(*) from messages where direction = 'in' and ${inMonth("created_at", 1, 2)})::int as msgs_month,
      (select count(*) from llm_usage where kind = 'llm' and ${inMonth("created_at", 1, 2)})::int as llm_runs_month,
      (select count(*) from llm_usage where kind = 'command' and ${inMonth("created_at", 1, 2)})::int as commands_month,
      (select coalesce(sum(input_tokens + output_tokens), 0) from llm_usage
        where ${inMonth("created_at", 1, 2)})::bigint as tokens_month,
      (select coalesce(sum(cost_usd), 0) from llm_usage where ${inMonth("created_at", 1, 2)})::float8 as cost_month,
      (select coalesce(sum(amount), 0) from charges
        where status = 'paid' and ${inMonth("paid_at", 1, 2)})::float8 as paid_month,
      (select count(*) from charges where status = 'paid' and ${inMonth("paid_at", 1, 2)})::int as paid_count_month,
      (select count(*) from llm_usage where kind = 'failure' and ${inMonth("created_at", 1, 2)})::int as failed_month,
      (select count(*) from llm_usage where kind = 'llm' and status = 'tool_error' and ${inMonth("created_at", 1, 2)})::int as tool_err_runs_month,
      (select coalesce(avg(duration_ms), 0) from llm_usage where kind = 'llm' and ${inMonth("created_at", 1, 2)})::float8 as avg_ms_month`, [month.year, month.month]);
  return { ...rows[0], tokens_month: Number(rows[0].tokens_month) };
}

export interface DayRow {
  day: string;
  msgs: number;
  llm_runs: number;
  commands: number;
  tokens: number;
  cost: number;
}

export async function getDailyUsage(tenantId: string, month: MonthSel): Promise<DayRow[]> {
  const sp = "at time zone 'America/Sao_Paulo'";
  const { rows } = await getPool().query(
    `with bounds as (
       select (${monthStart(2, 3)} ${sp})::date as first_day,
              (${monthEnd(2, 3)} ${sp})::date - 1 as last_day,
              (now() ${sp})::date as today),
     days as (
       select generate_series(first_day, least(last_day, today), interval '1 day')::date as day from bounds),
     m as (
       select (created_at ${sp})::date as day, count(*) as msgs from messages
       where tenant_id = $1 and direction = 'in' and ${inMonth("created_at", 2, 3)} group by 1),
     u as (
       select (created_at ${sp})::date as day,
              count(*) filter (where kind = 'llm') as llm_runs,
              count(*) filter (where kind = 'command') as commands,
              sum(input_tokens + output_tokens) as tokens, sum(cost_usd) as cost
       from llm_usage where tenant_id = $1 and ${inMonth("created_at", 2, 3)} group by 1)
     select to_char(days.day, 'DD/MM') as day,
            coalesce(m.msgs, 0)::int as msgs, coalesce(u.llm_runs, 0)::int as llm_runs,
            coalesce(u.commands, 0)::int as commands, coalesce(u.tokens, 0)::bigint as tokens,
            coalesce(u.cost, 0)::float8 as cost
     from days left join m using (day) left join u using (day)
     order by days.day desc`,
    [tenantId, month.year, month.month]
  );
  return rows.map((r) => ({ ...r, tokens: Number(r.tokens) }));
}

export interface GroupRow {
  tool_group: string;
  runs: number;
  tokens: number;
  cost: number;
}

export async function getUsageByGroup(tenantId: string, month: MonthSel): Promise<GroupRow[]> {
  const { rows } = await getPool().query(
    `select coalesce(tool_group, 'all') as tool_group, count(*)::int as runs,
            coalesce(sum(input_tokens + output_tokens), 0)::bigint as tokens,
            coalesce(sum(cost_usd), 0)::float8 as cost
     from llm_usage
     where tenant_id = $1 and kind = 'llm' and ${inMonth("created_at", 2, 3)}
     group by 1 order by tokens desc`,
    [tenantId, month.year, month.month]
  );
  return rows.map((r) => ({ ...r, tokens: Number(r.tokens) }));
}

export interface ChargeRow {
  id: string;
  client: string;
  amount: number;
  status: string;
  due_date: Date | null;
  paid_at: Date | null;
  payment_method: string | null;
}

export async function getRecentCharges(tenantId: string): Promise<ChargeRow[]> {
  const { rows } = await getPool().query(
    `select c.id, cl.name as client, c.amount::float8 as amount, c.status, c.due_date,
            c.paid_at, c.payment_method
     from charges c join clients cl on cl.id = c.client_id
     where c.tenant_id = $1
     order by c.created_at desc limit 15`,
    [tenantId]
  );
  return rows;
}

export interface WhatsappHealth {
  sent_24h: number;
  cold_24h: number;
  cold_judged: number;
  cold_delivered: number;
  cold_read: number;
  cold_errors: number;
}

/** Entrega das mensagens enviadas pelo assistente nas últimas 24 h. "Frias" são as enviadas a quem
 *  não escreveu para o número nas 24 h anteriores (cliente final, ou técnico que sumiu um dia): é
 *  a taxa de entrega delas que antecipa um bloqueio. Ignora os últimos 10 min (confirmações ainda
 *  chegando), como o alerta do scheduler. */
export async function getWhatsappHealth(): Promise<WhatsappHealth> {
  const { rows } = await getPool().query(`
    select count(*)::int as sent_24h,
           count(*) filter (where cold)::int as cold_24h,
           count(*) filter (where cold and sent_at < now() - interval '10 minutes')::int as cold_judged,
           count(*) filter (where cold and sent_at < now() - interval '10 minutes' and ack >= 2)::int as cold_delivered,
           count(*) filter (where cold and sent_at < now() - interval '10 minutes' and ack >= 3)::int as cold_read,
           count(*) filter (where cold and errored_at is not null)::int as cold_errors
    from wa_outbound
    where sent_at > now() - interval '24 hours'
      and (chat_id like '%@c.us' or chat_id like '%@lid')`); // só 1:1: grupos e Status não confirmam entrega
  return rows[0];
}


export interface PlatformDay {
  day: string;
  msgs: number;
  cost: number;
}

/** Mensagens recebidas e custo de IA por dia, somando todos os técnicos (mesma lógica de getDailyUsage). */
export async function getPlatformDaily(month: MonthSel): Promise<PlatformDay[]> {
  const sp = "at time zone 'America/Sao_Paulo'";
  const { rows } = await getPool().query(
    `with bounds as (
       select (${monthStart(1, 2)} ${sp})::date as first_day,
              (${monthEnd(1, 2)} ${sp})::date - 1 as last_day,
              (now() ${sp})::date as today),
     days as (
       select generate_series(first_day, least(last_day, today), interval '1 day')::date as day from bounds),
     m as (
       select (created_at ${sp})::date as day, count(*) as msgs from messages
       where direction = 'in' and ${inMonth("created_at", 1, 2)} group by 1),
     u as (
       select (created_at ${sp})::date as day, sum(cost_usd) as cost
       from llm_usage where ${inMonth("created_at", 1, 2)} group by 1)
     select to_char(days.day, 'DD/MM') as day, coalesce(m.msgs, 0)::int as msgs, coalesce(u.cost, 0)::float8 as cost
     from days left join m using (day) left join u using (day)
     order by days.day`,
    [month.year, month.month]
  );
  return rows;
}

export interface AiBalance {
  provider: "openai" | "groq";
  label: string;
  informed: number | null; // último saldo informado (US$)
  asOf: Date | null;
  spent: number; // gasto registrado depois de asOf (US$)
  estimated: number | null; // informed - spent
  perDay: number; // média de gasto dos últimos 7 dias (US$/dia)
  daysLeft: number | null;
}

// OpenAI = execuções do agente (kind 'llm'); Groq = transcrições de áudio (kind 'transcription').
const AI_PROVIDERS: { provider: "openai" | "groq"; label: string; kind: string }[] = [
  { provider: "openai", label: "OpenAI", kind: "llm" },
  { provider: "groq", label: "Groq", kind: "transcription" },
];

export async function getAiBalances(): Promise<AiBalance[]> {
  const pool = getPool();
  return Promise.all(
    AI_PROVIDERS.map(async ({ provider, label, kind }) => {
      const { rows } = await pool.query<{ balance: number | null; as_of: Date | null; spent: number; week: number }>(
        `with last as (select balance_usd, as_of from ai_balances where provider = $1 order by as_of desc limit 1)
         select (select balance_usd::float8 from last) as balance, (select as_of from last) as as_of,
                coalesce((select sum(cost_usd) from llm_usage where kind = $2 and created_at > (select as_of from last)), 0)::float8 as spent,
                coalesce((select sum(cost_usd) from llm_usage where kind = $2 and created_at > now() - interval '7 days'), 0)::float8 as week`,
        [provider, kind]
      );
      const r = rows[0];
      const estimated = r.balance === null ? null : Math.max(0, r.balance - r.spent);
      const perDay = r.week / 7;
      return {
        provider, label, informed: r.balance, asOf: r.as_of, spent: r.spent, estimated, perDay,
        daysLeft: estimated !== null && perDay > 0 ? estimated / perDay : null,
      };
    })
  );
}
