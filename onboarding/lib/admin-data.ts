import { getPool } from "@/lib/db";

// Dados de cada técnico para o painel admin (SOMENTE LEITURA). A conexão é a do dono do banco,
// que não sofre as policies de RLS do worker, então toda consulta filtra tenant_id explicitamente.

export const PAGE_SIZE = 50;

export interface Paged<T> {
  rows: T[];
  total: number;
  page: number;
  pages: number;
}

function page<T>(rows: T[], total: number, current: number, size = PAGE_SIZE): Paged<T> {
  return { rows, total, page: current, pages: Math.max(1, Math.ceil(total / size)) };
}

export function parsePage(raw: string | undefined): number {
  const n = Number(raw);
  return Number.isInteger(n) && n >= 1 && n <= 100000 ? n : 1;
}

export interface ClientRow {
  id: string;
  name: string;
  phone: string | null;
  address: string | null;
  notes: string | null;
  billing_day: number | null;
  active: boolean;
  created_at: Date;
  pools: number;
  visits: number;
  open_balance: number;
}

export async function listClients(tenantId: string): Promise<ClientRow[]> {
  const { rows } = await getPool().query(
    `select c.id, c.name, c.phone, c.address, c.notes, c.billing_day, c.active, c.created_at,
            (select count(*) from pools p where p.client_id = c.id and p.active)::int as pools,
            (select count(*) from visits v join pools p on p.id = v.pool_id
              where p.client_id = c.id and v.status = 'completed')::int as visits,
            coalesce((select sum(ch.amount) from charges ch
              where ch.client_id = c.id and ch.status in ('pending', 'overdue')), 0)::float8 as open_balance
     from clients c where c.tenant_id = $1
     order by c.active desc, c.name`,
    [tenantId]
  );
  return rows;
}

export interface PoolRow {
  id: string;
  nickname: string | null;
  client: string;
  volume_liters: number | null;
  treatment_type: string | null;
  monthly_fee: number | null;
  equipment: unknown;
  notes: string | null;
  active: boolean;
  last_visit: Date | null;
}

export async function listPools(tenantId: string): Promise<PoolRow[]> {
  const { rows } = await getPool().query(
    `select p.id, p.nickname, c.name as client, p.volume_liters::float8 as volume_liters,
            p.treatment_type, p.monthly_fee::float8 as monthly_fee, p.equipment, p.notes, p.active,
            (select max(v.visit_date) from visits v where v.pool_id = p.id and v.status = 'completed') as last_visit
     from pools p join clients c on c.id = p.client_id
     where p.tenant_id = $1
     order by p.active desc, c.name, p.nickname`,
    [tenantId]
  );
  return rows;
}

export interface VisitRow {
  id: string;
  status: string;
  scheduled_date: Date | null;
  visit_date: Date | null;
  checklist: Record<string, unknown> | null;
  notes: string | null;
  photos: number;
  recurrence_type: string | null;
  client: string;
  pool: string | null;
  products: string | null;
}

export const VISIT_STATUSES = ["completed", "scheduled", "cancelled"] as const;

export async function listVisits(tenantId: string, status: string | null, pageNo: number): Promise<Paged<VisitRow>> {
  const filter = status && (VISIT_STATUSES as readonly string[]).includes(status) ? status : null;
  const { rows } = await getPool().query(
    `select v.id, v.status, v.scheduled_date, v.visit_date, v.checklist, v.notes,
            coalesce(cardinality(v.photo_urls), 0)::int as photos, v.recurrence_type,
            c.name as client, p.nickname as pool,
            (select string_agg(pr.name || ' ' || vp.quantity::text || coalesce(' ' || pr.unit, ''), ', ')
               from visit_products vp join products pr on pr.id = vp.product_id
              where vp.visit_id = v.id) as products
     from visits v
     join pools p on p.id = v.pool_id
     join clients c on c.id = p.client_id
     where v.tenant_id = $1 and ($2::text is null or v.status = $2)
     order by coalesce(v.visit_date, v.scheduled_date) desc nulls last, v.created_at desc
     limit $3 offset $4`,
    [tenantId, filter, PAGE_SIZE, (pageNo - 1) * PAGE_SIZE]
  );
  const { rows: count } = await getPool().query(
    `select count(*)::int as n from visits where tenant_id = $1 and ($2::text is null or status = $2)`,
    [tenantId, filter]
  );
  return page(rows, count[0].n, pageNo);
}

export interface ChargeFullRow {
  id: string;
  client: string;
  amount: number;
  status: string;
  due_date: Date | null;
  paid_at: Date | null;
  payment_method: string | null;
  has_link: boolean;
  created_at: Date;
}

export async function listCharges(tenantId: string): Promise<ChargeFullRow[]> {
  const { rows } = await getPool().query(
    `select ch.id, c.name as client, ch.amount::float8 as amount, ch.status, ch.due_date, ch.paid_at,
            ch.payment_method, (ch.payment_link is not null) as has_link, ch.created_at
     from charges ch join clients c on c.id = ch.client_id
     where ch.tenant_id = $1
     order by ch.created_at desc`,
    [tenantId]
  );
  return rows;
}

export interface MessageRow {
  id: string;
  direction: string;
  content: string | null;
  created_at: Date;
}

/** Só direção, texto e horário. O metadata (evento bruto do WhatsApp) não é exibido. */
export async function listMessages(tenantId: string, pageNo: number): Promise<Paged<MessageRow>> {
  const { rows } = await getPool().query(
    `select id, direction, content, created_at from messages
     where tenant_id = $1 order by created_at desc, id limit $2 offset $3`,
    [tenantId, PAGE_SIZE * 2, (pageNo - 1) * PAGE_SIZE * 2]
  );
  const { rows: count } = await getPool().query(
    "select count(*)::int as n from messages where tenant_id = $1",
    [tenantId]
  );
  return page(rows, count[0].n, pageNo, PAGE_SIZE * 2);
}

/** Tenant e chave S3 da n-ésima foto (0-based) de uma visita. A chave vem do banco, nunca do cliente. */
export async function getVisitPhoto(visitId: string, index: number): Promise<{ tenantId: string; key: string } | null> {
  if (!/^[0-9a-f-]{36}$/i.test(visitId) || !Number.isInteger(index) || index < 0 || index > 50) return null;
  const { rows } = await getPool().query(
    "select tenant_id, photo_urls[$2] as key from visits where id = $1",
    [visitId, index + 1]
  );
  return rows[0]?.key ? { tenantId: rows[0].tenant_id, key: rows[0].key } : null;
}

export interface RunRow {
  id: string;
  created_at: Date;
  kind: string;
  tool_group: string | null;
  tools: string[] | null;
  tokens: number;
  cost_usd: number;
  duration_ms: number | null;
  status: string;
  tool_errors: number;
  error: string | null;
}

/** Execuções do agente (ferramentas chamadas, duração, erros). Só nomes de ferramentas: os argumentos nunca são gravados. */
export async function listRuns(tenantId: string, onlyProblems: boolean, pageNo: number): Promise<Paged<RunRow>> {
  const { rows } = await getPool().query(
    `select id, created_at, kind, tool_group, tools, (input_tokens + output_tokens)::int as tokens,
            cost_usd::float8 as cost_usd, duration_ms, status, tool_errors, error
     from llm_usage
     where tenant_id = $1 and ($2::boolean is false or status <> 'ok')
     order by created_at desc, id desc limit $3 offset $4`,
    [tenantId, onlyProblems, PAGE_SIZE, (pageNo - 1) * PAGE_SIZE]
  );
  const { rows: count } = await getPool().query(
    "select count(*)::int as n from llm_usage where tenant_id = $1 and ($2::boolean is false or status <> 'ok')",
    [tenantId, onlyProblems]
  );
  return page(rows.map((r) => ({ ...r, id: String(r.id) })), count[0].n, pageNo);
}

export interface ProblemRow extends RunRow {
  tenant_id: string;
  tenant_nome: string;
}

/** Erros do mês de todos os técnicos (para exportação). */
export async function listProblemsOfMonth(year: number, month: number): Promise<ProblemRow[]> {
  const { rows } = await getPool().query(
    `select u.id, u.created_at, u.kind, u.tool_group, u.tools, (u.input_tokens + u.output_tokens)::int as tokens,
            u.cost_usd::float8 as cost_usd, u.duration_ms, u.status, u.tool_errors, u.error,
            u.tenant_id, t.nome as tenant_nome
     from llm_usage u join tenants t on t.id = u.tenant_id
     where u.status <> 'ok'
       and u.created_at >= make_timestamptz($1::int, $2::int, 1, 0, 0, 0, 'America/Sao_Paulo')
       and u.created_at < make_timestamptz($1::int + ($2::int / 12), ($2::int % 12) + 1, 1, 0, 0, 0, 'America/Sao_Paulo')
     order by u.created_at desc limit 5000`,
    [year, month]
  );
  return rows.map((r) => ({ ...r, id: String(r.id) }));
}

