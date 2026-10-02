const WAHA_BASE_URL = process.env.WAHA_BASE_URL!;
const WAHA_API_KEY = process.env.WAHA_API_KEY!;

/** Normaliza um número de telefone em formato BR para o padrão do WAHA (ex: "5511999998888@c.us"). */
export function toWhatsappId(phone: string): string {
  const digits = phone.replace(/\D/g, "");
  const withCountryCode = digits.startsWith("55") ? digits : `55${digits}`;
  return `${withCountryCode}@c.us`;
}

export async function sendWhatsappText(whatsappId: string, text: string): Promise<void> {
  const res = await fetch(`${WAHA_BASE_URL}/api/sendText`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Api-Key": WAHA_API_KEY,
    },
    body: JSON.stringify({ session: "default", chatId: whatsappId, text }),
  });

  if (!res.ok) {
    const body = await res.text();
    throw new Error(`WAHA sendText failed (${res.status}): ${body}`);
  }
}
