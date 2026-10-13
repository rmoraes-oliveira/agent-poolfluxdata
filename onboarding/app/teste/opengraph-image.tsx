import { OG_SIZE, ogImage } from "@/lib/og";

export const size = OG_SIZE;
export const contentType = "image/png";
export const alt = "PoolFlux: 14 dias grátis para técnicos de piscina";

export default function Image() {
  return ogImage("Registre visitas e cobre pelo WhatsApp", "Assistente para técnicos de piscina. Texto ou áudio.", "14 DIAS GRÁTIS");
}
