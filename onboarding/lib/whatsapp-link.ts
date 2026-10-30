// Link wa.me do botão "Testar pelo WhatsApp": abre o chat do assistente com o pedido de teste já escrito.
// O código entre colchetes é a origem do clique; o webhook (webhook/trial_request.py) a lê e grava no lead.

export const TRIAL_MESSAGE = "Quero testar o PoolFlux por 14 dias";

/** Só letras, números, ponto, hífen e sublinhado, como o webhook espera. */
export function cleanOrigin(raw: string | null | undefined): string {
  return (raw ?? "").replace(/[^\w.\-]/g, "").slice(0, 30).toLowerCase();
}

/** Devolve null quando o número do assistente não está configurado (a página cai no formulário). */
export function trialWhatsappLink(number: string | undefined, origin?: string | null): string | null {
  const digits = (number ?? "").replace(/\D/g, "");
  if (!/^55\d{10,11}$/.test(digits)) return null;
  const tag = cleanOrigin(origin) || "site";
  return `https://wa.me/${digits}?text=${encodeURIComponent(`${TRIAL_MESSAGE} [${tag}]`)}`;
}
