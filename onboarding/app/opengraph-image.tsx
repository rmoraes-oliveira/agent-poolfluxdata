import { OG_SIZE, ogImage } from "@/lib/og";

export const size = OG_SIZE;
export const contentType = "image/png";
export const alt = "PoolFlux: o assistente de WhatsApp para técnicos de piscina";

export default function Image() {
  return ogImage("Sua operação inteira, numa conversa.", "O assistente de WhatsApp para técnicos de piscina.");
}
