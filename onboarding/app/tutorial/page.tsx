import type { Metadata } from "next";

import { Shell } from "../_legal/Legal";

export const metadata: Metadata = {
  title: "Tutorial — como usar o PoolFluxData",
  description: "Passo a passo para cadastrar clientes, registrar visitas, agendar e cobrar pelo WhatsApp.",
};

type Msg = { from: "me" | "bot"; text: string };

// WhatsApp-style *bold* inside the mock chat bubbles.
const wa = (text: string) =>
  text.split(/(\*[^*]+\*)/).map((part, i) =>
    part.startsWith("*") && part.endsWith("*") && part.length > 2
      ? <b key={i}>{part.slice(1, -1)}</b>
      : part,
  );

const Chat = ({ msgs, label }: { msgs: Msg[]; label: string }) => (
  <div className="tphone" role="img" aria-label={label}>
    {msgs.map((m, i) => (
      <div key={i} className={`bubble ${m.from}`}>{wa(m.text)}</div>
    ))}
  </div>
);

type Step = {
  id: string;
  toc: string;
  title: string;
  intro: string;
  say: string[];
  tip?: string;
  chat: Msg[];
};

const STEPS: Step[] = [
  {
    id: "clientes",
    toc: "Clientes e piscinas",
    title: "Cadastre clientes e piscinas",
    intro:
      "Mande os dados do jeito que vierem, sem formulário. O assistente confere se o cliente já existe antes de criar outro e mostra o que foi salvo.",
    say: [
      "Cadastrar cliente João Silva, telefone 11 99999-8888",
      "Nova piscina para o João, 30 mil litros, tratamento com cloro",
      "Muda o telefone da Maria para 11 97777-6666",
      "A mensalidade da piscina da Maria agora é 299 reais",
    ],
    tip: "<b>Dia de cobrança.</b> Informe o dia do mês em que o cliente é cobrado (de 1 a 28) e a mensalidade da piscina. Sem os dois, a piscina não entra na geração automática de cobranças.",
    chat: [
      { from: "me", text: "novo cliente: Carlos Pereira, telefone 11 98888-7777" },
      { from: "bot", text: "*Nome:* Carlos Pereira\n*Telefone:* 11988887777\n\nCliente cadastrado ✅ Quer informar o endereço ou o dia de cobrança?" },
      { from: "me", text: "dia 10. e cadastra uma piscina de 30 mil litros, cloro" },
      { from: "bot", text: "*Cliente:* Carlos Pereira\n*Volume:* 30000 L\n*Tratamento:* cloro\n\nPiscina cadastrada ✅" },
    ],
  },
  {
    id: "visitas",
    toc: "Registrar visitas",
    title: "Registre a visita na hora",
    intro:
      "Terminou a limpeza? Diga como estava a piscina e o que você fez. Pode falar o nome do cliente só pelo primeiro nome. Se ele tiver telefone cadastrado, recebe o resumo da visita no WhatsApp.",
    say: [
      "Registra visita do João: pH 7.2, cloro 1.5, troquei o filtro",
      "Acabei na casa da Maria, pH 7.4, usei 400 g de cloro granulado",
      "Visita de ontem na piscina do Pedro, pH 7.0",
    ],
    tip: "<b>Fotos.</b> Mande as fotos <i>antes</i> de registrar. O assistente avisa que recebeu e anexa tudo à próxima visita que você registrar (vale por 30 minutos). Também funcionam documentos e vídeos.",
    chat: [
      { from: "me", text: "📷 [foto da piscina]" },
      { from: "bot", text: "📸 Foto recebido! Vou anexar na próxima visita que você registrar." },
      { from: "me", text: "registra visita do joão, ph 7.2, cloro 1.5, usei 400g de cloro granulado" },
      { from: "bot", text: "*Cliente:* João Silva\n*pH:* 7.2\n*Cloro livre:* 1.5\n*Produto usado:* 400 g de cloro granulado\n*Fotos:* 1\n\nVisita registrada ✅ Resumo enviado ao cliente." },
    ],
  },
  {
    id: "agenda",
    toc: "Agenda",
    title: "Agende visitas, únicas ou recorrentes",
    intro:
      "Diga o cliente, o dia e a hora. Para visitas que se repetem, informe a frequência (semanal, quinzenal ou mensal) e as próximas datas são criadas automaticamente. Para ver o que vem por aí, é só perguntar.",
    say: [
      "Marca visita na piscina do João na terça às 9h",
      "Agenda toda segunda às 8h na piscina da Maria",
      "O que tenho agendado nos próximos 10 dias?",
    ],
    tip: "<b>Cliente com mais de uma piscina?</b> O assistente pergunta qual delas antes de agendar ou registrar. Responda com o nome da piscina.",
    chat: [
      { from: "me", text: "agenda toda segunda às 8h na piscina da maria" },
      { from: "bot", text: "A Maria tem duas piscinas. Qual delas?\n1. Casa\n2. Chácara" },
      { from: "me", text: "casa" },
      { from: "bot", text: "*Cliente:* Maria Souza\n*Piscina:* Casa\n*Início:* segunda, 8h\n*Repetição:* semanal\n\nAgendado ✅ (12 visitas criadas)" },
    ],
  },
  {
    id: "corrigir",
    toc: "Corrigir e cancelar",
    title: "Errou? Corrija sem refazer",
    intro:
      "Dá para ajustar a data, as medições ou as observações de uma visita já registrada, cancelar uma visita lançada por engano e pedir de novo as fotos de uma visita. O histórico é preservado.",
    say: [
      "Na última visita da Maria, escreve nas observações: lavei o filtro",
      "Cancela a visita duplicada do João",
      "Manda de novo as fotos da última visita da Maria",
    ],
    tip: "<b>Confirmação.</b> Cancelar visita e desativar cliente ou piscina são ações que o assistente só faz depois do seu “sim”.",
    chat: [
      { from: "me", text: "cancela a visita duplicada do joão" },
      { from: "bot", text: "Encontrei duas visitas do João em 02/10. Cancelar a segunda (14:32)?" },
      { from: "me", text: "sim" },
      { from: "bot", text: "Visita cancelada ✅ O histórico foi mantido." },
    ],
  },
  {
    id: "cobrancas",
    toc: "Cobranças",
    title: "Cobre pelo WhatsApp",
    intro:
      "Primeiro você cadastra seus dados para receber (uma vez só). Depois, gere o link de pagamento e envie ao cliente. O dinheiro vai para a sua conta. O assistente sempre pede a sua confirmação antes de gerar a cobrança e antes de enviar o link.",
    say: [
      "Como eu faço pra receber pagamento dos meus clientes?",
      "Gera uma cobrança de 150 reais pro João",
      "Quais cobranças estão pendentes?",
    ],
    tip: "<b>Confira antes de confirmar.</b> Valor, cliente e vencimento aparecem na pergunta. Você é responsável pelas cobranças que confirma.",
    chat: [
      { from: "me", text: "gera uma cobrança de 150 reais pro joão" },
      { from: "bot", text: "Gerar uma cobrança de R$ 150,00 para João Silva, vencimento 10/10?" },
      { from: "me", text: "pode" },
      { from: "bot", text: "Cobrança gerada ✅\nLink: (link de pagamento)\n\nQuer que eu envie o link para o WhatsApp do João?" },
    ],
  },
  {
    id: "relatorios",
    toc: "Relatórios e dosagem",
    title: "Entenda seus números",
    intro:
      "Pergunte quanto faturou, quanto produto gastou e como estão os parâmetros de uma piscina. O assistente também sugere ajustes de dosagem e mostra se um parâmetro vem subindo ou caindo nas últimas visitas.",
    say: [
      "Quanto eu faturei esse mês?",
      "Quanto cloro usei na casa da Maria nos últimos 15 dias?",
      "Os parâmetros da piscina do João estão bons?",
      "O pH da Maria vem subindo?",
    ],
    tip: "<b>Use como apoio.</b> As sugestões de dosagem são orientativas e não substituem a sua avaliação nem o rótulo do produto.",
    chat: [
      { from: "me", text: "o ph da piscina da maria vem subindo?" },
      { from: "bot", text: "Nas últimas 5 visitas o pH da Maria foi de 7.2 para 7.6: tendência de alta. Vale ficar de olho." },
    ],
  },
  {
    id: "assinatura",
    toc: "Assinatura",
    title: "Gerencie sua assinatura",
    intro:
      "Para trocar o cartão, ver faturas ou cancelar, peça no próprio WhatsApp. O assistente envia um link seguro do Stripe. Não há fidelidade.",
    say: ["Quero trocar o cartão da minha assinatura", "Quero ver minhas faturas"],
    chat: [
      { from: "me", text: "quero trocar o cartão da minha assinatura" },
      { from: "bot", text: "Aqui está o link para gerenciar sua assinatura: (link seguro)" },
    ],
  },
];

const HELP = [
  ["Não recebi o código de confirmação", "Confira se digitou o número com DDD. Se pediu vários códigos seguidos, aguarde 15 minutos e tente de novo."],
  ["O assistente não respondeu", "Há um limite de 20 mensagens por minuto. Aguarde um instante e envie de novo."],
  ["Ele não achou meu cliente", "Cadastre o cliente primeiro (“Cadastrar cliente …”). Se o cliente estiver desativado, peça para reativá-lo."],
  ["Ele entendeu errado", "Peça a correção na hora (“na verdade foi pH 7.4”) ou use as opções de corrigir visita. Confira sempre o resumo que ele mostra."],
];

export default function Tutorial() {
  return (
    <Shell>
      <main className="tut">
        <div className="tut-hero">
          <p className="eyebrow">Tutorial</p>
          <h1 className="h1" style={{ fontSize: "clamp(36px, 6vw, 64px)" }}>
            Comece em <span className="grad">5 minutos.</span>
          </h1>
          <p className="lead" style={{ maxWidth: 640, margin: "20px auto 0" }}>
            Tudo acontece numa conversa de WhatsApp. Escreva ou mande um áudio, do seu jeito.
          </p>
          <p className="price-note">As conversas abaixo são exemplos ilustrativos: as respostas reais podem variar um pouco.</p>
          <ul className="toc">
            <li><a href="#comecar">Primeiros passos</a></li>
            {STEPS.map((s) => (
              <li key={s.id}><a href={`#${s.id}`}>{s.toc}</a></li>
            ))}
            <li><a href="#duvidas">Se algo der errado</a></li>
          </ul>
        </div>

        <section className="tstep" id="comecar" style={{ gridTemplateColumns: "1fr" }}>
          <div>
            <span className="tnum">1</span>
            <h2>Primeiros passos</h2>
            <ol className="ol">
              <li><span><b>Assine</b> na <a href="/assinar" style={{ color: "var(--aqua)" }}>página de assinatura</a>: informe seu nome e WhatsApp.</span></li>
              <li><span><b>Confirme o código</b> de 6 dígitos que chega no seu WhatsApp (vale 10 minutos) e conclua o pagamento.</span></li>
              <li><span><b>Receba as boas-vindas.</b> Em instantes o assistente manda uma mensagem no mesmo WhatsApp. Salve o contato e é só responder.</span></li>
              <li><span><b>Fale do seu jeito.</b> Não existem comandos decorados: escreva como falaria com um colega, ou mande um áudio.</span></li>
            </ol>
            <div className="tip">
              <b>Como o assistente se comporta.</b> Responde sempre em português, é direto ao ponto, pergunta só o que for
              indispensável (como “qual piscina?”) e pede confirmação antes de qualquer ação que envolva dinheiro ou seja
              difícil de desfazer.
            </div>
          </div>
        </section>

        {STEPS.map((s, i) => (
          <section className="tstep" id={s.id} key={s.id}>
            <div>
              <span className="tnum">{i + 2}</span>
              <h2>{s.title}</h2>
              <p>{s.intro}</p>
              <span className="say-label">Experimente dizer</span>
              <ul className="say">
                {s.say.map((t) => <li key={t}>{t}</li>)}
              </ul>
              {s.tip && <div className="tip" dangerouslySetInnerHTML={{ __html: s.tip }} />}
            </div>
            <Chat msgs={s.chat} label={`Exemplo de conversa: ${s.toc}`} />
          </section>
        ))}

        <section className="tstep" id="duvidas" style={{ gridTemplateColumns: "1fr" }}>
          <div>
            <h2>Se algo der errado</h2>
            <div className="qa">
              {HELP.map(([q, a]) => (
                <div key={q}><b>{q}</b><span>{a}</span></div>
              ))}
            </div>
            <div className="cta-row" style={{ justifyContent: "flex-start", marginTop: 32 }}>
              <a href="/assinar" className="btn btn-primary">Assinar por R$ 99,90/mês</a>
              <a href="/" className="btn btn-ghost">Voltar ao início ›</a>
            </div>
          </div>
        </section>
      </main>
    </Shell>
  );
}
