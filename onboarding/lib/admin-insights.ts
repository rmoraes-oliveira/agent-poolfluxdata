import { type MonthSel } from "@/lib/admin-month";
import { type TrialRow } from "@/lib/admin-funnel";
import { getPool } from "@/lib/db";

// Consultas "inteligentes" do painel: o que merece atenção e o funil de testes.

export interface AttentionItem {
  id: string;
  nome: string;
  kind: string;
  severity: "alta" | "media" | "baixa";
  detail: string;
}

const inMonth = (col: string) =>
  `${col} >= make_timestamptz($1::int, $2::int, 1, 0, 0, 0, 'America/Sao_Paulo')
   and ${col} < make_timestamptz($1::int + ($2::int / 12), ($2::int % 12) + 1, 1, 0, 0, 0, 'America/Sao_Paulo')`;

/**
 * Técnicos que precisam de uma ação sua: pagamento suspenso, agente falhando, custo de IA acima do
 * limite, teste acabando ou vencido, sem atividade e sem recebimento habilitado. Ordenado por gravidade.
 */
export async function getAttention(month: MonthSel, costAlertUsd: number): Promise<AttentionItem[]> {
  const { rows } = await getPool().query(
    `with last_msg as (
       select tenant_id, max(created_at) as last_in from messages where direction = 'in' group by tenant_id),
     usage_m as (
       select tenant_id,
              coalesce(sum(cost_usd), 0) as cost,
              count(*) filter (where kind = 'llm') as runs,
              count(*) filter (where kind = 'failure') as failed,
              count(*) filter (where kind = 'llm' and status = 'tool_error') as tool_err
       from llm_usage where ${inMonth("created_at")} group by tenant_id)
     select * from (
       select t.id, t.nome, 'pagamento_suspenso' as kind, 'alta' as severity,
              'assinatura suspensa (pagamento recusado ou cancelamento pendente)' as detail
         from tenants t where t.status = 'suspenso' and t.plano <> 'trial'
       union all
       select t.id, t.nome, 'erros_agente', 'alta',
              format('%s mensagem(ns) não processada(s) e %s execução(ões) com erro de ferramenta no mês', u.failed, u.tool_err)
         from tenants t join usage_m u on u.tenant_id = t.id
         where u.failed >= 3 or (u.runs >= 10 and u.tool_err::float / u.runs > 0.2)
       union all
       select t.id, t.nome, 'custo_alto', 'media',
              format('custo de IA de US$ %s no mês (limite de alerta: US$ %s)', replace(round(u.cost::numeric, 2)::text, '.', ','), replace($3::numeric::text, '.', ','))
         from tenants t join usage_m u on u.tenant_id = t.id where u.cost > $3::numeric
       union all
       select t.id, t.nome, 'teste_vencendo', 'media',
              format('teste acaba em %s', to_char(t.trial_ends_at at time zone 'America/Sao_Paulo', 'DD/MM'))
         from tenants t
         where t.plano = 'trial' and t.status = 'ativo' and t.trial_ends_at > now()
           and t.trial_ends_at <= now() + interval '3 days'
       union all
       select t.id, t.nome, 'teste_vencido', 'media',
              format('teste venceu em %s sem converter', to_char(t.trial_ends_at at time zone 'America/Sao_Paulo', 'DD/MM'))
         from tenants t where t.plano = 'trial' and t.status = 'suspenso' and t.trial_converted_at is null
       union all
       select t.id, t.nome, 'sem_atividade', 'media',
              case when l.last_in is null then 'nunca mandou mensagem'
                   else format('sem mensagens há %s dias', floor(extract(epoch from now() - l.last_in) / 86400)) end
         from tenants t left join last_msg l on l.tenant_id = t.id
         where t.status = 'ativo' and coalesce(t.activated_at, t.created_at) < now() - interval '3 days'
           and (l.last_in is null or l.last_in < now() - interval '7 days')
       union all
       select t.id, t.nome, 'connect_pendente', 'baixa',
              'ainda não habilitou o recebimento (Stripe Connect): não consegue cobrar os clientes'
         from tenants t
         where t.status = 'ativo' and t.plano <> 'trial' and not t.stripe_connect_ready
           and coalesce(t.activated_at, t.created_at) < now() - interval '7 days'
     ) x
     order by case severity when 'alta' then 0 when 'media' then 1 else 2 end, nome
     limit 60`,
    [month.year, month.month, costAlertUsd]
  );
  return rows;
}

export const ATTENTION_LABELS: Record<string, string> = {
  pagamento_suspenso: "Pagamento suspenso",
  erros_agente: "Agente com erros",
  custo_alto: "Custo de IA alto",
  teste_vencendo: "Teste acabando",
  teste_vencido: "Teste vencido",
  sem_atividade: "Sem atividade",
  connect_pendente: "Sem recebimento habilitado",
};

/** Todos os acessos de teste (ativos, vencidos e convertidos), com o engajamento de cada um. */
export async function listTrials(): Promise<TrialRow[]> {
  const { rows } = await getPool().query(
    `select t.id, t.nome, t.plano, t.status, t.created_at, t.trial_ends_at, t.trial_converted_at,
            (select whatsapp_id from tenant_phones where tenant_id = t.id order by is_primary desc, created_at limit 1) as whatsapp_id,
            (select count(*) from clients c where c.tenant_id = t.id and c.active)::int as clients,
            (select count(*) from visits v where v.tenant_id = t.id and v.status = 'completed')::int as visits,
            (select count(*) from messages m where m.tenant_id = t.id and m.direction = 'in')::int as msgs,
            (select coalesce(sum(u.cost_usd), 0) from llm_usage u where u.tenant_id = t.id)::float8 as cost_usd,
            (select max(m.created_at) from messages m where m.tenant_id = t.id and m.direction = 'in') as last_msg
     from tenants t
     where t.plano = 'trial' or t.trial_converted_at is not null
     order by (t.trial_converted_at is not null), t.trial_ends_at nulls last, t.created_at desc`
  );
  return rows;
}
