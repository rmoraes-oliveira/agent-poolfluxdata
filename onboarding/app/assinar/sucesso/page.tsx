import type { Metadata } from "next";

import { Shell } from "../../_legal/Legal";

export const metadata: Metadata = {
  title: "Assinatura confirmada — PoolFluxData",
  robots: { index: false },
};

const TRY = [
  "Cadastrar cliente João Silva, telefone 11 99999-8888",
  "Registra visita do João: pH 7.2, cloro 1.5, troquei o filtro",
  "Quais cobranças estão pendentes?",
];

export default function Sucesso() {
  return (
    <Shell cta={false}>
      <main className="ok">
        <div className="ok-badge" aria-hidden="true">
          <svg width="40" height="40" viewBox="0 0 24 24" fill="none">
            <path d="M5.5 12.5l4.2 4.2L18.5 7.5" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </div>
        <h1>Tudo certo! <span className="grad">Bem-vindo.</span></h1>
        <p className="lead">
          Recebemos o seu pagamento. Em instantes o assistente manda uma mensagem de boas-vindas no seu WhatsApp.
        </p>

        <ol className="nexts">
          <li>
            <div>
              <b>Abra o WhatsApp</b>
              <span>A mensagem chega no mesmo número que você cadastrou. Salve o contato do assistente.</span>
            </div>
          </li>
          <li>
            <div>
              <b>Responda como em uma conversa</b>
              <span>Não precisa decorar comandos. Escreva do seu jeito ou mande um áudio.</span>
            </div>
          </li>
          <li>
            <div>
              <b>Comece cadastrando um cliente</b>
              <span>Depois é só registrar a primeira visita, agendar a próxima e, quando quiser, cobrar.</span>
            </div>
          </li>
        </ol>

        <div className="try">
          <span className="say-label">Para o primeiro dia, experimente</span>
          <ul className="say">
            {TRY.map((t) => <li key={t}>{t}</li>)}
          </ul>
        </div>

        <div className="cta-row" style={{ marginTop: 40 }}>
          <a href="/tutorial" className="btn btn-primary">Ver o tutorial completo</a>
        </div>

        <p className="ok-help">
          A mensagem não chegou em alguns minutos? Confira se o número cadastrado está correto.
          Para trocar o cartão, ver faturas ou cancelar, peça no próprio WhatsApp:
          o assistente envia o link.
        </p>
      </main>
    </Shell>
  );
}
