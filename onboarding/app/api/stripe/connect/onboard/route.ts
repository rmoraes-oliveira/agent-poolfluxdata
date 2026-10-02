import { NextRequest, NextResponse } from "next/server";
import { getPool } from "@/lib/db";
import { stripe } from "@/lib/stripe";

const APP_URL = process.env.APP_URL ?? "http://localhost:3001";

async function gerarAccountLink(tenantId: string): Promise<
  { url: string } | { error: string; status: number }
> {
  const pool = getPool();
  const { rows } = await pool.query(
    "select id, nome, status, stripe_connect_account_id from tenants where id = $1",
    [tenantId]
  );
  const tenant = rows[0];

  if (!tenant) {
    return { error: "tenant não encontrado", status: 404 };
  }
  if (tenant.status !== "ativo") {
    return {
      error: "sua assinatura PoolFluxData precisa estar ativa antes de configurar o recebimento de pagamentos",
      status: 409,
    };
  }

  let connectAccountId: string = tenant.stripe_connect_account_id;

  if (!connectAccountId) {
    const account = await stripe.accounts.create({
      type: "express",
      country: "BR",
      capabilities: {
        card_payments: { requested: true },
        transfers: { requested: true },
      },
      business_type: "individual",
      metadata: { tenant_id: tenant.id },
    });
    connectAccountId = account.id;

    await pool.query(
      "update tenants set stripe_connect_account_id = $2 where id = $1",
      [tenant.id, connectAccountId]
    );
  }

  // Account Link é de uso único e expira em minutos — sempre gerado na
  // hora, nunca reaproveitado entre chamadas (diferente do accountId,
  // que persiste).
  const accountLink = await stripe.accountLinks.create({
    account: connectAccountId,
    refresh_url: `${APP_URL}/api/stripe/connect/onboard?tenant_id=${tenant.id}&refresh=1`,
    return_url: `${APP_URL}/stripe/connect/retorno?tenant_id=${tenant.id}`,
    type: "account_onboarding",
  });

  return { url: accountLink.url };
}

export async function POST(req: NextRequest) {
  const { tenantId } = await req.json();

  if (!tenantId) {
    return NextResponse.json({ error: "tenantId é obrigatório" }, { status: 400 });
  }

  const result = await gerarAccountLink(tenantId);
  if ("error" in result) {
    return NextResponse.json({ error: result.error }, { status: result.status });
  }
  return NextResponse.json({ url: result.url });
}

// O Stripe chama esta rota via GET (refresh_url) quando o Account Link
// anterior expira antes do técnico terminar o preenchimento — não é uma
// chamada da tool conectar_pagamentos, é o próprio Stripe redirecionando
// o navegador de volta. Precisa gerar um novo link e redirecionar (não
// devolver JSON), senão o técnico cai num 405 no meio do onboarding.
export async function GET(req: NextRequest) {
  const tenantId = req.nextUrl.searchParams.get("tenant_id");

  if (!tenantId) {
    return NextResponse.json({ error: "tenant_id é obrigatório" }, { status: 400 });
  }

  const result = await gerarAccountLink(tenantId);
  if ("error" in result) {
    return NextResponse.json({ error: result.error }, { status: result.status });
  }
  return NextResponse.redirect(result.url);
}
