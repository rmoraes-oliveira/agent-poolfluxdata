import type { Metadata } from "next";
import { headers } from "next/headers";
import { redirect } from "next/navigation";

import { Shell } from "../_legal/Legal";
import { trialWhatsappLink } from "../../lib/whatsapp-link";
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

export default async function Teste({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const q = await searchParams;
  const first = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v);
  const wa = first(q.form) === "1" ? null : trialWhatsappLink(process.env.ASSISTANT_WHATSAPP_NUMBER, first(q.utm_source) || first(q.ref));
  // No celular vai direto para o WhatsApp do assistente. No computador o wa.me abre uma tela intermediária,
  // então mostra a página com o botão. O formulário puro fica em /teste?form=1 ou sem número configurado.
  const mobile = /android|iphone|ipad|ipod|mobile/i.test((await headers()).get("user-agent") ?? "");
  if (wa && mobile && first(q.form) !== "1") redirect(wa);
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
              {wa
                ? "Seu acesso é liberado na hora, assim que você mandar a mensagem. "
                : "Os 14 dias de teste começam quando liberarmos o seu acesso, e eles são liberados aos poucos, um a um. "}
              Quer ver antes como funciona? Veja o{" "}
              <a href="/tutorial">tutorial</a>.
            </span>
          </div>
        </aside>
        {wa ? (
          <div className="formcard">
            <h2>Quero testar por 14 dias</h2>
            <p className="sub">
              Toque no botão e mande a mensagem que já está pronta. Eu te respondo no WhatsApp e libero o teste na hora,
              sem cartão e sem preencher formulário.
            </p>
            <a href={wa} className="btn btn-primary" rel="noopener">Testar pelo WhatsApp</a>
            <details className="wa-alt">
              <summary>Prefere que a gente te chame?</summary>
              <LeadForm />
            </details>
          </div>
        ) : (
          <LeadForm />
        )}
      </main>
    </Shell>
  );
}
