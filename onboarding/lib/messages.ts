// Mensagens de WhatsApp enviadas pelo app de onboarding e pelo painel admin.

export const WELCOME_MESSAGE = `🎉 Cadastro confirmado! Seu PoolFluxData já está ativo.

Você já pode falar comigo por aqui para:
• 📋 Cadastrar clientes e piscinas
• 🧪 Registrar uma visita (pH, cloro, produtos usados)
• 💰 Consultar cobranças pendentes
• 📊 Ver o consumo de produtos de um cliente

Exemplos do que você pode mandar agora:
"Cadastrar cliente João Silva, telefone 11999998888"
"Registrar visita na piscina do João: pH 7.2, cloro 1.5, troquei o filtro"
"Quais cobranças estão pendentes?"

Pode mandar em texto normal ou em áudio, sem formato fixo — eu entendo.

Guia completo com exemplos: ${process.env.APP_URL ?? "https://poolfluxdata.com"}/tutorial

Bora começar? 🏊`;

/** Boas-vindas do acesso experimental: avisa até quando vale e reaproveita o guia de uso. */
export function trialWelcomeMessage(endsAt: Date, nome: string): string {
  const until = endsAt.toLocaleDateString("pt-BR", { timeZone: "America/Sao_Paulo" });
  const first = nome.trim().split(/\s+/)[0];
  return `🎁 Olá, ${first}! Liberamos seu acesso de teste ao PoolFluxData, sem custo, até ${until}.

${WELCOME_MESSAGE.replace(/^.*\n\n/, "")}`;
}

/** Fim do teste com pagamento confirmado: mesmo tenant, então os dados do técnico continuam. */
export const CONVERTED_MESSAGE = `✅ Assinatura confirmada! Obrigado por continuar com o PoolFluxData.

Seus clientes, piscinas e visitas continuam aqui, do jeito que você deixou. É só seguir conversando comigo, em texto ou áudio.

Qualquer dúvida, o guia está em ${process.env.APP_URL ?? "https://poolfluxdata.com"}/tutorial 🏊`;
