// Aviso ao operador (Telegram e/ou Slack), melhor esforço: nunca derruba a requisição que o disparou.
// Mesmas variáveis do worker (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, SLACK_WEBHOOK_URL); sem nenhuma, não faz nada.
export async function notifyOperator(text: string): Promise<void> {
  const jobs: Promise<unknown>[] = [];
  const token = process.env.TELEGRAM_BOT_TOKEN;
  const chat = process.env.TELEGRAM_CHAT_ID;
  if (token && chat) {
    jobs.push(
      fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat_id: chat, text }),
        signal: AbortSignal.timeout(8000),
      })
    );
  }
  if (process.env.SLACK_WEBHOOK_URL) {
    jobs.push(
      fetch(process.env.SLACK_WEBHOOK_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
        signal: AbortSignal.timeout(8000),
      })
    );
  }
  // Sem imprimir o erro bruto: a URL da chamada ao Telegram carrega o token do bot.
  await Promise.allSettled(jobs);
}
