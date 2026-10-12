import { loginOrigin } from "@/lib/admin-auth";
import { getPool } from "@/lib/db";

/**
 * Registra no admin_audit uma consulta a dados de técnico ou uma ação do admin. Falha
 * fechada de propósito: se o registro não puder ser gravado, a página que mostraria os dados
 * também falha, para não existir acesso sem rastro.
 */
export async function audit(action: string, tenantId: string | null, detail?: string): Promise<void> {
  const origin = await loginOrigin();
  await getPool().query(
    `insert into admin_audit (action, tenant_id, tenant_nome, detail, origin)
     values ($1, $2, (select nome from tenants where id = $2), $3, $4)`,
    [action, tenantId, detail ?? null, origin]
  );
}

export interface AuditRow {
  id: string;
  action: string;
  tenant_id: string | null;
  tenant_nome: string | null;
  detail: string | null;
  origin: string | null;
  created_at: Date;
}

export async function listAudit(limit = 300): Promise<AuditRow[]> {
  const { rows } = await getPool().query(
    `select id, action, tenant_id, tenant_nome, detail, origin, created_at
     from admin_audit order by created_at desc, id desc limit $1`,
    [limit]
  );
  return rows;
}
