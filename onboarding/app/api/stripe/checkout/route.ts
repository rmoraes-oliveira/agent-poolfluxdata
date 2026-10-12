import { NextRequest, NextResponse } from "next/server";
import { getPool } from "@/lib/db";
import { stripe, STRIPE_PRICE_ID } from "@/lib/stripe";
import { isConvertibleTrial } from "@/lib/trial";

const APP_URL = process.env.APP_URL ?? "http://localhost:3001";

export async function POST(req: NextRequest) {
  const { tenantId } = await req.json();

  if (!tenantId) {
    return NextResponse.json({ error: "tenantId é obrigatório" }, { status: 400 });
  }

  const pool = getPool();
  const { rows } = await pool.query(
    "select id, nome, plano, status from tenants where id = $1",
    [tenantId]
  );
  const tenant = rows[0];

  if (!tenant) {
    return NextResponse.json({ error: "tenant não encontrado" }, { status: 404 });
  }
  // pending_payment: cadastro novo. Teste (ativo ou já vencido): conversão em assinatura.
  if (tenant.status !== "pending_payment" && !isConvertibleTrial(tenant)) {
    return NextResponse.json(
      { error: `tenant em status inesperado: ${tenant.status}` },
      { status: 409 }
    );
  }

  const session = await stripe.checkout.sessions.create({
    mode: "subscription",
    line_items: [{ price: STRIPE_PRICE_ID, quantity: 1 }],
    success_url: `${APP_URL}/assinar/sucesso?tenant_id=${tenant.id}`,
    cancel_url: `${APP_URL}/assinar?tenant_id=${tenant.id}&cancelado=1`,
    client_reference_id: tenant.id,
    metadata: { tenant_id: tenant.id },
    subscription_data: {
      metadata: { tenant_id: tenant.id },
    },
  });

  return NextResponse.json({ url: session.url });
}
