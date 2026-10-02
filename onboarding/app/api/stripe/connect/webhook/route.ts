import { NextRequest, NextResponse } from "next/server";
import Stripe from "stripe";
import { getPool } from "@/lib/db";
import { sendWhatsappText } from "@/lib/waha";
import { stripe } from "@/lib/stripe";

// Endpoint SEPARADO do /api/stripe/webhook principal — eventos de contas
// Connect (account.updated etc) usam um signing secret próprio,
// configurado no Stripe Dashboard em Connect > Webhooks (não confundir
// com STRIPE_WEBHOOK_SECRET, que é da conta principal da plataforma).
const STRIPE_CONNECT_WEBHOOK_SECRET = process.env.STRIPE_CONNECT_WEBHOOK_SECRET!;

const CONNECT_READY_MESSAGE = `✅ Seus dados de pagamento foram confirmados! Agora você já pode gerar cobranças para seus clientes direto pelo WhatsApp — é só pedir "gerar cobrança para [cliente]".`;

export const runtime = "nodejs";

async function markCobrancaPaid(cobrancaId: string) {
  const pool = getPool();
  const client = await pool.connect();
  try {
    await client.query("begin");

    // Idempotente: só atualiza + avisa se ainda estava pendente.
    const { rows } = await client.query(
      `update charges
       set status = 'paid', paid_at = now()
       where id = $1 and status = 'pending'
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

async function markConnectReady(stripeAccountId: string) {
  const pool = getPool();
  const client = await pool.connect();
  try {
    await client.query("begin");

    // Idempotente: só marca/avisa na transição false -> true.
    const { rows } = await client.query(
      `update tenants
       set stripe_connect_ready = true
       where stripe_connect_account_id = $1 and stripe_connect_ready = false
       returning id`,
      [stripeAccountId]
    );

    if (rows.length === 0) {
      await client.query("rollback");
      return;
    }

    const tenantId = rows[0].id;
    const { rows: phoneRows } = await client.query(
      "select whatsapp_id from tenant_phones where tenant_id = $1 and is_primary = true limit 1",
      [tenantId]
    );

    await client.query("commit");

    if (phoneRows[0]?.whatsapp_id) {
      await sendWhatsappText(phoneRows[0].whatsapp_id, CONNECT_READY_MESSAGE);
    }
  } catch (err) {
    await client.query("rollback");
    throw err;
  } finally {
    client.release();
  }
}

export async function POST(req: NextRequest) {
  const rawBody = await req.text();
  const signature = req.headers.get("stripe-signature");

  let event: Stripe.Event;
  try {
    event = stripe.webhooks.constructEvent(rawBody, signature!, STRIPE_CONNECT_WEBHOOK_SECRET);
  } catch (err) {
    return NextResponse.json({ error: `assinatura inválida: ${err}` }, { status: 400 });
  }

  switch (event.type) {
    case "account.updated": {
      const account = event.data.object as Stripe.Account;
      if (account.charges_enabled) {
        await markConnectReady(account.id);
      }
      break;
    }

    case "checkout.session.completed": {
      // Este evento chega tanto para o checkout da assinatura do técnico
      // (conta principal) quanto para o de cobrança do cliente final
      // (conta Connect) SE ambos apontarem para este mesmo endpoint —
      // aqui só processamos o que tem cobranca_id no metadata (o da
      // assinatura tem tenant_id mas não cobranca_id, e tem seu próprio
      // handler em /api/stripe/webhook).
      const session = event.data.object as Stripe.Checkout.Session;
      const cobrancaId = session.metadata?.cobranca_id;
      if (cobrancaId) {
        await markCobrancaPaid(cobrancaId);
      }
      break;
    }

    default:
      break;
  }

  return NextResponse.json({ received: true });
}
