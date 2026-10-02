import Stripe from "stripe";

// Instanciado sob demanda (não no module load) — o Next.js importa este
// módulo ao coletar as rotas durante `next build`, momento em que
// STRIPE_SECRET_KEY ainda não existe (só é injetada em runtime pelo
// docker-compose). Instanciar eagerly aqui quebrava o build com
// "Neither apiKey nor config.authenticator provided".
let _stripe: Stripe | undefined;

function getStripe(): Stripe {
  if (!_stripe) {
    _stripe = new Stripe(process.env.STRIPE_SECRET_KEY!, {
      apiVersion: "2024-10-28.acacia",
    });
  }
  return _stripe;
}

// Proxy para manter o uso existente (`stripe.checkout.sessions.create(...)`)
// em todos os call sites sem precisar trocar `stripe` por `getStripe()`
// em cada arquivo — a instanciação real só acontece no primeiro acesso
// a uma propriedade, que já é em runtime (dentro de um handler de rota).
export const stripe: Stripe = new Proxy({} as Stripe, {
  get(_target, prop, receiver) {
    return Reflect.get(getStripe(), prop, receiver);
  },
});

export const STRIPE_PRICE_ID = process.env.STRIPE_PRICE_ID!;

// Comissão da plataforma sobre cada cobrança que o cliente final paga ao
// técnico via Stripe Connect (application_fee_amount) — não confundir
// com a assinatura do técnico (STRIPE_PRICE_ID acima), fluxo separado.
export const PLATFORM_FEE_PERCENT = Number(process.env.PLATFORM_FEE_PERCENT ?? "7");

export function calculateApplicationFeeAmount(valorEmCentavos: number): number {
  return Math.round(valorEmCentavos * (PLATFORM_FEE_PERCENT / 100));
}
