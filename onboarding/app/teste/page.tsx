import type { Metadata } from "next";

import { Shell } from "../_legal/Legal";
import LeadForm from "./LeadForm";

export const metadata: Metadata = {
  title: "Teste grátis — PoolFlux",
  description: "Peça 14 dias de teste gratuito do assistente de WhatsApp para técnicos de piscina.",
  openGraph: {
    title: "14 dias grátis — PoolFlux",
    description: "Registre visitas, agende e cobre pelo WhatsApp. Sem app e sem cartão.",
  },
};

const BENEFITS = [
  "Registre visitas por texto ou áudio, direto no WhatsApp",
  "Agenda com visitas recorrentes",
  "Cobrança por link de pagamento",
  "14 dias grátis, sem cartão, sem instalar app e sem fidelidade",
];

export default function Teste() {
  return (
    <Shell cta={false}>
      <main className="signup">
        <aside className="plan">
          <p className="eyebrow">Teste grátis por 14 dias</p>
          <h1>Veja o PoolFlux funcionando com os seus clientes.</h1>
          <ul className="checks">
            {BENEFITS.map((t) => (
              <li key={t}>
                <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                  <circle cx="12" cy="12" r="11" fill="currentColor" opacity=".2" />
                  <path d="M7 12.5l3.2 3.2L17 9" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
                {t}
              </li>
            ))}
          </ul>
          <div className="plan-note">
            <span>
              Os 14 dias de teste começam quando liberarmos o seu acesso, e eles são liberados aos poucos, um a um. Quer ver antes como funciona? Veja o{" "}
              <a href="/tutorial">tutorial</a>.
            </span>
          </div>
        </aside>
        <LeadForm />
      </main>
    </Shell>
  );
}
