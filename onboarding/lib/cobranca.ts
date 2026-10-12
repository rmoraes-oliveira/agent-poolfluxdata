import { getPool } from "@/lib/db";
import { sendWhatsappText } from "@/lib/waha";

// Baixa de uma cobrança paga pelo link do Stripe (cliente final). Compartilhada pelos dois
// webhooks: a sessão de cobrança é criada na conta principal (destination charge), então o
// evento pode chegar em /api/stripe/webhook ou em /api/stripe/connect/webhook, conforme a
// configuração dos endpoints no Stripe. É idempotente, então receber nos dois não duplica.
export async function markCobrancaPaid(cobrancaId: string) {
  const pool = getPool();
  const client = await pool.connect();
  try {
    await client.query("begin");

    // Idempotente: só atualiza + avisa se ainda estava em aberto. Inclui
    // 'overdue': o scheduler marca as vencidas, e um pagamento depois do
    // vencimento também precisa baixar a cobrança.
    const { rows } = await client.query(
      `update charges
       set status = 'paid', paid_at = now(), payment_method = 'stripe'
       where id = $1 and status in ('pending', 'overdue')
       returning tenant_id, amount`,
      [cobrancaId]
    );

    if (rows.length === 0) {
      await client.query("rollback");
      return;
    }

    const { tenant_id: tenantId, amount } = rows[0];
    const { rows: phoneRows } = await client.query(
      "select whatsapp_id from tenant_phones where tenant_id = $1 and is_primary = true limit 1",
      [tenantId]
    );

    await client.query("commit");

    if (phoneRows[0]?.whatsapp_id) {
      await sendWhatsappText(
        phoneRows[0].whatsapp_id,
        `💰 Cobrança de R$ ${Number(amount).toFixed(2)} foi paga pelo cliente!`
      );
    }
  } catch (err) {
    await client.query("rollback");
    throw err;
  } finally {
    client.release();
  }
}
