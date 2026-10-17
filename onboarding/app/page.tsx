import type { Metadata } from "next";

import Reveal from "./Reveal";
import "./landing.css";

export const metadata: Metadata = {
  title: "PoolFlux — o assistente de WhatsApp para técnicos de piscina",
  description:
    "Registre visitas, agende, cobre e acompanhe seus clientes conversando no WhatsApp. R$ 99,90 por mês.",
};

const CTA = "/assinar";

const Check = () => (
  <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <circle cx="12" cy="12" r="11" fill="currentColor" opacity=".18" />
    <path d="M7 12.5l3.2 3.2L17 9" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

const icon = (d: string) => (
  <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={d} />
  </svg>
);

const FEATURES = [
  { t: "Visitas em segundos", d: "pH, cloro, filtro e produtos usados. Digite ou mande um áudio — o registro fica salvo no histórico da piscina.", i: "M9 11l3 3L22 4M21 12v7a2 2 0 01-2 2H5a2 2 0 01-2-2V5a2 2 0 012-2h11" },
  { t: "Agenda sem esforço", d: "Visitas únicas ou recorrentes (semanal, quinzenal, mensal). Pergunte o que tem para os próximos dias.", i: "M8 2v4M16 2v4M3 10h18M5 4h14a2 2 0 012 2v14a2 2 0 01-2 2H5a2 2 0 01-2-2V6a2 2 0 012-2z" },
  { t: "Cobrança por link", d: "Gere o link de pagamento e envie direto ao seu cliente. O valor cai na sua conta, via Stripe Connect.", i: "M2 7h20v12a2 2 0 01-2 2H4a2 2 0 01-2-2V7zM2 7l2-4h16l2 4M12 12v4M10 14h4" },
  { t: "Fotos que viram prova", d: "Mande as fotos da visita e elas ficam anexadas ao registro. Seu cliente recebe o resumo no WhatsApp dele.", i: "M23 19a2 2 0 01-2 2H3a2 2 0 01-2-2V8a2 2 0 012-2h4l2-3h6l2 3h4a2 2 0 012 2zM12 17a4 4 0 100-8 4 4 0 000 8z" },
  { t: "Dosagem e tendências", d: "Veja se os parâmetros estão bons, receba sugestão de ajuste e acompanhe se o pH sobe ou desce ao longo das visitas.", i: "M3 17l6-6 4 4 8-8M14 7h7v7" },
  { t: "Relatórios do mês", d: "Quanto produto você gastou, quanto faturou e o que ainda está pendente — por período ou por cliente.", i: "M4 19V5M4 19h16M8 15v-4M12 15V8M16 15v-6" },
];

const FAQ = [
  ["Preciso instalar algum aplicativo?", "Não. Tudo acontece no WhatsApp que você já usa. Você só confirma seu número na hora de assinar."],
  ["Posso mandar áudio em vez de digitar?", "Sim. Os áudios são transcritos e tratados como qualquer outra mensagem — ótimo para quando você está com as mãos molhadas."],
  ["O assistente cobra meus clientes sozinho?", "Nunca. Qualquer ação com dinheiro, como gerar uma cobrança ou enviar um link, só acontece depois da sua confirmação."],
  ["Como recebo os pagamentos?", "Pelo Stripe Connect: você cadastra seus dados bancários uma vez e o valor das cobranças vai direto para a sua conta. Aplicam-se as taxas do Stripe e uma comissão da plataforma de 7% sobre as cobranças geradas aqui."],
  ["Posso cancelar quando quiser?", "Sim. Peça no próprio WhatsApp: o assistente envia o link para você gerenciar ou cancelar a assinatura, sem fidelidade."],
  ["Meus dados ficam separados dos de outros técnicos?", "Sim. Cada conta só enxerga os próprios clientes, piscinas e visitas."],
];

// WhatsApp-style *bold* inside the mock chat bubbles.
const wa = (text: string) =>
  text.split(/(\*[^*]+\*)/).map((part, i) =>
    part.startsWith("*") && part.endsWith("*") && part.length > 2
      ? <b key={i}>{part.slice(1, -1)}</b>
      : part,
  );

const WAVE = [6, 12, 9, 16, 11, 7, 14, 18, 10, 6, 13, 9, 15, 8, 5];

export default function Landing() {
  return (
    <main className="lp">
      <header className="nav">
        <a href="#top" className="brand"><img src="/icon.svg" alt="" width={28} height={28} className="brand-icon" />PoolFlux</a>
        <nav className="nav-links" aria-label="Seções">
          <a href="#recursos">Recursos</a>
          <a href="#como-funciona">Como funciona</a>
          <a href="#preco">Preço</a>
          <a href="#duvidas">Dúvidas</a>
          <a href="/tutorial">Tutorial</a>
        </nav>
        <a href={CTA} className="btn btn-primary btn-sm">Assinar</a>
      </header>

      <section id="top" className="hero">
        <div className="wrap">
          <p className="eyebrow">Para técnicos de piscina</p>
          <h1 className="h1">
            Sua operação inteira,<br />
            <span className="grad">numa conversa.</span>
          </h1>
          <p className="lead">
            Registre visitas, agende, cobre e acompanhe seus clientes pelo WhatsApp. Sem planilha, sem app novo.
          </p>
          <div className="cta-row">
            <a href={CTA} className="btn btn-primary">Assinar por R$ 99,90/mês</a>
            <a href="/teste" className="btn btn-ghost">Testar grátis por 14 dias</a>
            <a href="#como-funciona" className="btn btn-ghost">Ver como funciona ›</a>
          </div>
          <p className="price-note">Sem fidelidade. Cancele quando quiser.</p>

          <div className="phone" role="img" aria-label="Exemplo de conversa com o assistente no WhatsApp">
            <div className="screen">
              <div className="chat-head">
                <span className="avatar" />
                <span>PoolFlux<small>assistente</small></span>
              </div>
              <div className="chat">
                <div className="bubble me">
                  <span className="voice">
                    ▶
                    <span className="wave">{WAVE.map((h, i) => <i key={i} style={{ height: h }} />)}</span>
                    0:07
                  </span>
                </div>
                <div className="bubble bot">
                  {wa("*Cliente:* Maria Souza\n*pH:* 7.4\n*Cloro livre:* 1.5\n*Produto:* 400 g de cloro granulado\n\nVisita registrada ✅\nResumo enviado para a Maria.")}
                </div>
                <div className="bubble me">gera uma cobrança de 150 reais pro João</div>
                <div className="bubble bot">
                  {"Gerar uma cobrança de R$ 150,00 para João Silva, vencimento 10/10?"}
                </div>
                <div className="bubble me">pode</div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="band dark" id="foco">
        <div className="wrap center">
          <Reveal>
            <h2 className="h2">Feito para quem está <span className="grad">no campo.</span></h2>
            <p className="lead" style={{ maxWidth: 760, margin: "20px auto 0" }}>
              Você está com a mão molhada, o sol na cabeça e o próximo cliente esperando.
              Falar com o assistente leva o tempo de uma mensagem.
            </p>
          </Reveal>
        </div>
      </section>

      <section className="band" id="recursos">
        <div className="wrap">
          <Reveal className="show">
            <div className="show-text">
              <p className="eyebrow">Registro</p>
              <h2 className="h2">Visita feita. Registro pronto.</h2>
              <p className="lead">
                Diga o que fez do jeito que falaria a um colega. O assistente organiza pH, cloro, filtro e produtos —
                e avisa o seu cliente.
              </p>
            </div>
            <div className="show-art" aria-hidden="true">
              <div className="chip r"><b>Você</b>acabei na casa da Maria, ph 7.4, troquei o filtro</div>
              <div className="chip"><b>Assistente</b>Visita registrada. Resumo enviado ao cliente.</div>
            </div>
          </Reveal>
        </div>
      </section>

      <section className="band dark">
        <div className="wrap">
          <Reveal className="show flip">
            <div className="show-text">
              <p className="eyebrow">Cobrança</p>
              <h2 className="h2">Cobrar sem constrangimento.</h2>
              <p className="lead">
                Gere o link de pagamento, confirme e envie direto ao WhatsApp do cliente.
                O dinheiro vai para a sua conta, e nada é cobrado sem o seu “pode”.
              </p>
            </div>
            <div className="show-art" aria-hidden="true">
              <div className="chip r"><b>Você</b>cobra 150 do João</div>
              <div className="chip"><b>Assistente</b>Gerar cobrança de R$ 150,00 para João Silva? Confirma?</div>
              <div className="chip r"><b>Você</b>confirma</div>
            </div>
          </Reveal>
        </div>
      </section>

      <section className="band tinted">
        <div className="wrap center">
          <Reveal>
            <p className="eyebrow">Tudo em um lugar</p>
            <h2 className="h2">Do cadastro ao relatório.</h2>
          </Reveal>
          <Reveal>
            <div className="cards" style={{ textAlign: "left" }}>
              {FEATURES.map((f) => (
                <article className="card" key={f.t}>
                  <div className="ico">{icon(f.i)}</div>
                  <h3>{f.t}</h3>
                  <p>{f.d}</p>
                </article>
              ))}
            </div>
          </Reveal>
        </div>
      </section>

      <section className="band dark" id="como-funciona">
        <div className="wrap">
          <Reveal>
            <p className="eyebrow">Como funciona</p>
            <h2 className="h2">Três passos e você já está usando.</h2>
            <div className="steps">
              <div className="step"><h3>Assine</h3><p>Informe seu nome e WhatsApp, confirme o código que chega na conversa e finalize o pagamento.</p></div>
              <div className="step"><h3>Cadastre conversando</h3><p>Mande o nome e o telefone do cliente e os dados da piscina. Sem formulários.</p></div>
              <div className="step"><h3>Registre, agende, cobre</h3><p>A partir daí, é só escrever ou falar. O assistente cuida do resto.</p></div>
            </div>
          </Reveal>
        </div>
      </section>

      <section className="band" id="preco">
        <div className="wrap center">
          <Reveal>
            <p className="eyebrow">Preço</p>
            <h2 className="h2">Um plano. Simples.</h2>
            <div className="price">
              <div className="amount">R$ 99,90<small> /mês</small></div>
              <ul className="checks">
                {["Cadastro de clientes e piscinas pela conversa", "Registro de visitas por texto e áudio", "Agenda com visitas recorrentes", "Cobranças por link de pagamento", "Relatórios, dosagem e tendências", "Cancele quando quiser"].map((t) => (
                  <li key={t}><Check />{t}</li>
                ))}
              </ul>
              <a href={CTA} className="btn btn-primary" style={{ width: "100%" }}>Assinar agora</a>
            </div>
          </Reveal>
        </div>
      </section>

      <section className="band tinted" id="duvidas">
        <div className="wrap">
          <Reveal>
            <h2 className="h2 center">Perguntas frequentes</h2>
            <div className="faq">
              {FAQ.map(([q, a]) => (
                <details key={q}>
                  <summary>{q}</summary>
                  <p>{a}</p>
                </details>
              ))}
            </div>
          </Reveal>
        </div>
      </section>

      <section className="band dark">
        <div className="wrap center">
          <Reveal>
            <h2 className="h2">Menos papel. <span className="grad">Mais piscinas.</span></h2>
            <div className="cta-row">
              <a href={CTA} className="btn btn-light">Assinar por R$ 99,90/mês</a>
            </div>
          </Reveal>
        </div>
      </section>

      <footer className="foot">
        <div className="wrap">
          <span>© {new Date().getFullYear()} PoolFlux</span>
          <span className="foot-links">
            <a href="/tutorial">Tutorial</a>
            <a href="/termos">Termos de Uso</a>
            <a href="/privacidade">Política de Privacidade</a>
          </span>
        </div>
      </footer>
    </main>
  );
}
