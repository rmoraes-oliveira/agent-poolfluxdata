import type { Metadata } from "next";

import { Shell } from "../_legal/Legal";
import SignupForm from "./SignupForm";

export const metadata: Metadata = {
  title: "Assinar — PoolFluxData",
  description: "Assine o assistente de WhatsApp para técnicos de piscina por R$ 99,90 por mês.",
};

const INCLUDED = [
  "Registro de visitas por texto e áudio",
  "Agenda com visitas recorrentes",
  "Cobranças por link de pagamento",
  "Relatórios, dosagem e tendências",
];

export default function Assinar() {
  return (
    <Shell>
      <main className="signup">
        <aside className="plan">
          <p className="eyebrow">Plano PoolFluxData</p>
          <h1>O assistente de WhatsApp para técnicos de piscina.</h1>
          <div className="amount">R$ 99,90<small> /mês</small></div>
          <ul className="checks">
            {INCLUDED.map((t) => (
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
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <rect x="4" y="10" width="16" height="11" rx="2" />
              <path d="M8 10V7a4 4 0 018 0v3" />
            </svg>
            <span>
              Pagamento seguro pelo Stripe. Sem fidelidade: cancele quando quiser, pelo próprio WhatsApp.
              Quer ver como funciona antes? Veja o <a href="/tutorial">tutorial</a>.
            </span>
          </div>
        </aside>
        <SignupForm />
      </main>
    </Shell>
  );
}
