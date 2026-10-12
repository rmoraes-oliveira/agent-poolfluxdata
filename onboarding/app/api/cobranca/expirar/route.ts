import { NextRequest, NextResponse } from "next/server";
import { stripe } from "@/lib/stripe";

// Expira a Checkout Session de uma cobrança que o técnico baixou à mão
// (Pix, dinheiro...), para o cliente não conseguir pagar de novo pelo link.
// Chamada só pelo worker (rede interna do Docker), depois de marcar a
// cobrança como paga. O Cloudflare Tunnel e o Caddy bloqueiam /api/cobranca*
// para fora. Expirar uma sessão já paga ou já expirada é inofensivo: o Stripe
// responde erro e tratamos como "nada a fazer".
export async function POST(req: NextRequest) {
  const { sessionId } = await req.json();

  if (typeof sessionId !== "string" || !sessionId.startsWith("cs_")) {
    return NextResponse.json({ error: "sessionId inválido" }, { status: 400 });
  }

  try {
    await stripe.checkout.sessions.expire(sessionId);
    return NextResponse.json({ expired: true });
  } catch (err) {
    const message = err instanceof Error ? err.message : "erro desconhecido";
    // Sessão já completa (cliente pagou antes) ou já expirada.
    return NextResponse.json({ expired: false, reason: message }, { status: 200 });
  }
}
