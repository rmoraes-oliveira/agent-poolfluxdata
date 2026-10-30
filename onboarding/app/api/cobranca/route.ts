import { NextRequest, NextResponse } from "next/server";
import { getPool } from "@/lib/db";
import { calculateApplicationFeeAmount, stripe } from "@/lib/stripe";

const APP_URL = process.env.APP_URL ?? "http://localhost:3001";

// Cria uma Checkout Session de pagamento único NA CONTA PRINCIPAL da
// plataforma (destination charge via payment_intent_data.transfer_data,
// não {stripeAccount: ...} que seria direct charge) — o valor entra no
// saldo da plataforma e é transferido automaticamente para a conta
// Connect do técnico, com application_fee_amount retido. Stripe não
// aceita mais direct charges ({stripeAccount: ...}) para contas Express
// criadas em plataformas novas ("not supported for new platforms",
// confirmado em teste real com erro 400 da API) — destination charges é
// o padrão correto para esse modelo de negócio (plataforma intermediando
// serviço prestado pelo técnico). Diferente de /api/stripe/checkout
// (assinatura do técnico com a PoolFlux) e de /api/stripe/portal
// (gestão dessa assinatura) — três rotas, três contas/fluxos de
// dinheiro diferentes.
export async function POST(req: NextRequest) {
  const { tenantId, cobrancaId, valor, clienteNome } = await req.json();

  if (!tenantId || !cobrancaId || !valor || !clienteNome) {
    return NextResponse.json(
      { error: "tenantId, cobrancaId, valor e clienteNome são obrigatórios" },
      { status: 400 },
    );
  }

  const pool = getPool();

  const { rows: tenantRows } = await pool.query(
    "select stripe_connect_account_id, stripe_connect_ready from tenants where id = $1",
    [tenantId],
  );
  const tenant = tenantRows[0];

  if (!tenant?.stripe_connect_account_id || !tenant.stripe_connect_ready) {
    return NextResponse.json(
      {
        error:
          "conta de recebimento ainda não configurada ou não confirmada pelo Stripe",
      },
      { status: 409 },
    );
  }

  // valor e clienteNome vêm do chamador (worker/billing.py), não são
  // rebuscados por cobrancaId aqui: essa chamada acontece dentro da
  // transação que criou a linha em `charges` (ver worker/main.py), e
  // esta rota usa um pool de conexão separado — antes do commit do
  // chamador, uma query aqui não enxergaria a linha ainda (isolamento de
  // transação do Postgres). Confirmado em teste real: reconsultar
  // retornava 404 mesmo com a cobrança já inserida.
  const valorEmCentavos = Math.round(Number(valor) * 100);

  let session;
  try {
    session = await stripe.checkout.sessions.create({
      mode: "payment",
      line_items: [
        {
          price_data: {
            currency: "brl",
            unit_amount: valorEmCentavos,
            product_data: { name: `Manutenção de piscina — ${clienteNome}` },
          },
          quantity: 1,
        },
      ],
      payment_intent_data: {
        application_fee_amount: calculateApplicationFeeAmount(valorEmCentavos),
        transfer_data: { destination: tenant.stripe_connect_account_id },
      },
      success_url: `${APP_URL}/cobranca/sucesso`,
      cancel_url: `${APP_URL}/cobranca/cancelada`,
      metadata: { cobranca_id: cobrancaId, tenant_id: tenantId },
    });
  } catch (err) {
    // Sempre JSON com mensagem em português: o worker repassa `error` ao
    // técnico no WhatsApp. Sem este catch, o Next devolvia 500 com HTML e o
    // worker quebrava no resp.json().
    console.error("cobranca: falha ao criar Checkout Session", err);
    const e = err as { param?: string; code?: string };
    if (e.code === "resource_missing" && e.param?.includes("transfer_data")) {
      return NextResponse.json(
        {
          error:
            "sua conta de recebimento não foi reconhecida pelo Stripe (provavelmente foi criada em outro ambiente). Peça um novo link de configuração de recebimento e refaça o cadastro; depois é só gerar a cobrança de novo.",
        },
        { status: 409 },
      );
    }
    return NextResponse.json(
      {
        error:
          "o Stripe não conseguiu gerar o link de pagamento agora. Tente de novo em alguns minutos.",
      },
      { status: 502 },
    );
  }

  // Não faz UPDATE em `charges` aqui de propósito: essa linha está
  // bloqueada pela transação do worker que a criou (ver comentário
  // acima sobre isolamento de transação) — um UPDATE nesta mesma
  // conexão ficaria esperando o lock liberar, sem nunca completar a
  // tempo da resposta HTTP (confirmado em teste real: o link voltava
  // certo pro técnico, mas nunca era persistido no banco). Quem
  // persiste stripe_checkout_session_id/payment_link é o próprio
  // worker (create_charge_and_generate_link), na mesma conexão/
  // transação que já tem o lock da linha.
  return NextResponse.json({ sessionId: session.id, url: session.url });
}
