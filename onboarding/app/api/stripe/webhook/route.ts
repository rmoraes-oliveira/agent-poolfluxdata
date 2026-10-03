import { NextRequest, NextResponse } from "next/server";
import Stripe from "stripe";
import { getPool } from "@/lib/db";
import { sendWhatsappText } from "@/lib/waha";
import { stripe } from "@/lib/stripe";

const STRIPE_WEBHOOK_SECRET = process.env.STRIPE_WEBHOOK_SECRET!;

const WELCOME_MESSAGE = `🎉 Cadastro confirmado! Seu PoolFluxData já está ativo.

Você já pode falar comigo por aqui para:
• 📋 Cadastrar clientes e piscinas
• 🧪 Registrar uma visita (pH, cloro, produtos usados)
• 💰 Consultar cobranças pendentes
• 📊 Ver o consumo de produtos de um cliente

Exemplos do que você pode mandar agora:
"Cadastrar cliente João Silva, telefone 11999998888"
"Registrar visita na piscina do João: pH 7.2, cloro 1.5, troquei o filtro"
"Quais cobranças estão pendentes?"

Pode mandar em texto normal ou em áudio, sem formato fixo — eu entendo.

Guia completo com exemplos: ${process.env.APP_URL ?? "https://poolfluxdata.com"}/tutorial

Bora começar? 🏊`;

const SUSPENDED_MESSAGE = `⚠️ Não conseguimos confirmar o pagamento da sua assinatura PoolFluxData.

Seu acesso ao agente foi suspenso temporariamente. Regularize o pagamento no link enviado por e-mail pelo Stripe para voltar a usar.`;

const CANCELLED_MESSAGE = `Sua assinatura do PoolFluxData foi cancelada e o acesso ao agente foi encerrado.

Se quiser voltar a usar, é só assinar novamente: ${process.env.ONBOARDING_URL ?? "https://poolfluxdata.com/assinar"}`;

// Precisamos do corpo bruto (não parseado) para validar a assinatura do Stripe.
export const runtime = "nodejs";

async function findTenantIdBySubscription(subscriptionId: string): Promise<string | null> {
  const pool = getPool();
  const { rows } = await pool.query(
    "select id from tenants where stripe_subscription_id = $1",
    [subscriptionId]
  );
  return rows[0]?.id ?? null;
}

async function findTenantIdByCustomer(customerId: string): Promise<string | null> {
  const pool = getPool();
  const { rows } = await pool.query(
    "select id from tenants where stripe_customer_id = $1",
    [customerId]
  );
  return rows[0]?.id ?? null;
}

async function setTenantStatus(
  tenantId: string,
  status: "suspenso" | "cancelado",
  message: string
) {
  const pool = getPool();
  const client = await pool.connect();
  try {
    await client.query("begin");

    // Idempotência: se já está nesse status (evento duplicado, ou já
    // cancelado e chega um payment_failed tardio), não reenvia mensagem.
    const { rows } = await client.query(
      `update tenants set status = $2 where id = $1 and status != $2 returning id`,
      [tenantId, status]
    );

    const { rows: phoneRows } = await client.query(
      "select whatsapp_id from tenant_phones where tenant_id = $1 and is_primary = true limit 1",
      [tenantId]
    );

    await client.query("commit");

    if (rows.length > 0 && phoneRows[0]?.whatsapp_id) {
      await sendWhatsappText(phoneRows[0].whatsapp_id, message);
    }
  } catch (err) {
    await client.query("rollback");
    throw err;
  } finally {
    client.release();
  }
}

async function activateTenant(tenantId: string, stripeCustomerId: string, stripeSubscriptionId: string) {
  const pool = getPool();
  const client = await pool.connect();
  try {
    await client.query("begin");

    const { rows } = await client.query(
      `update tenants
       set status = 'ativo',
           stripe_customer_id = $2,
           stripe_subscription_id = $3,
           activated_at = now()
       where id = $1 and status = 'pending_payment'
       returning id`,
      [tenantId, stripeCustomerId, stripeSubscriptionId]
    );

    if (rows.length === 0) {
      // Idempotência: já ativado por um evento anterior, ou tenant em
      // status inesperado. Não é erro — apenas não repetimos a ativação.
      await client.query("rollback");
      return false;
    }

    const { rows: phoneRows } = await client.query(
      "select whatsapp_id from tenant_phones where tenant_id = $1 and is_primary = true limit 1",
      [tenantId]
    );

    await client.query("commit");

    const whatsappId = phoneRows[0]?.whatsapp_id;
    if (whatsappId) {
      await sendWhatsappText(whatsappId, WELCOME_MESSAGE);
    }
    return true;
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
    event = stripe.webhooks.constructEvent(rawBody, signature!, STRIPE_WEBHOOK_SECRET);
  } catch (err) {
    return NextResponse.json({ error: `assinatura inválida: ${err}` }, { status: 400 });
  }

  switch (event.type) {
    case "checkout.session.completed": {
      const session = event.data.object as Stripe.Checkout.Session;
      const tenantId = session.metadata?.tenant_id ?? session.client_reference_id;

      if (!tenantId) {
        return NextResponse.json({ error: "tenant_id ausente no evento" }, { status: 400 });
      }

      await activateTenant(
        tenantId,
        session.customer as string,
        session.subscription as string
      );
      break;
    }

    case "invoice.payment_failed": {
      const invoice = event.data.object as Stripe.Invoice;
      const subscriptionId = invoice.subscription as string | null;
      const customerId = invoice.customer as string | null;

      const tenantId = subscriptionId
        ? await findTenantIdBySubscription(subscriptionId)
        : customerId
          ? await findTenantIdByCustomer(customerId)
          : null;

      // Nem toda falha de pagamento vem de uma assinatura já ativada por
      // aqui (ex: cliente de teste no dashboard) — se não achar tenant,
      // apenas ignora em vez de falhar o webhook.
      if (tenantId) {
        await setTenantStatus(tenantId, "suspenso", SUSPENDED_MESSAGE);
      }
      break;
    }

    case "customer.subscription.deleted": {
      const subscription = event.data.object as Stripe.Subscription;
      const tenantId =
        subscription.metadata?.tenant_id ??
        (await findTenantIdBySubscription(subscription.id));

      if (tenantId) {
        await setTenantStatus(tenantId, "cancelado", CANCELLED_MESSAGE);
      }
      break;
    }

    default:
      break;
  }

  return NextResponse.json({ received: true });
}
