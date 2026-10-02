import { NextRequest, NextResponse } from "next/server";
import { getPool } from "@/lib/db";
import { stripe } from "@/lib/stripe";

const APP_URL = process.env.APP_URL ?? "http://localhost:3001";

export async function POST(req: NextRequest) {
  const { tenantId } = await req.json();

  if (!tenantId) {
    return NextResponse.json({ error: "tenantId é obrigatório" }, { status: 400 });
  }

  const pool = getPool();
  const { rows } = await pool.query(
    "select stripe_customer_id from tenants where id = $1",
    [tenantId]
  );
  const tenant = rows[0];

  if (!tenant) {
    return NextResponse.json({ error: "tenant não encontrado" }, { status: 404 });
  }
  if (!tenant.stripe_customer_id) {
    return NextResponse.json(
      { error: "tenant ainda não tem uma assinatura ativa no Stripe" },
      { status: 409 }
    );
  }

  const session = await stripe.billingPortal.sessions.create({
    customer: tenant.stripe_customer_id,
    return_url: `${APP_URL}/assinar/sucesso?tenant_id=${tenantId}`,
  });

  return NextResponse.json({ url: session.url });
}
