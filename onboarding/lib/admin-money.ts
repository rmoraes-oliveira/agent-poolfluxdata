// Receita e margem por técnico no mês. TUDO aqui é ESTIMATIVA a partir do que o banco sabe:
// o preço do plano e as taxas vêm da configuração (env), não do que o Stripe liquidou de fato.
// A lógica fica num módulo puro para ser testada sem Next nem banco.

export interface MoneyConfig {
  subscriptionBrl: number; // preço mensal do plano (SUBSCRIPTION_PRICE_BRL)
  platformFeePct: number; // comissão sobre cobranças dos clientes finais (PLATFORM_FEE_PERCENT)
  usdBrl: number; // câmbio para converter o custo da IA (USD_BRL_RATE)
  stripePct: number; // taxa do Stripe em % (STRIPE_FEE_PERCENT); 0 = não configurada
  stripeFixedBrl: number; // taxa fixa por transação (STRIPE_FEE_FIXED_BRL); 0 = não configurada
}

function num(raw: string | undefined, fallback: number): number {
  const value = Number((raw ?? "").replace(",", "."));
  return raw !== undefined && raw.trim() !== "" && Number.isFinite(value) && value >= 0 ? value : fallback;
}

export function moneyConfig(env: Record<string, string | undefined> = process.env): MoneyConfig {
  return {
    subscriptionBrl: num(env.SUBSCRIPTION_PRICE_BRL, 99.9),
    platformFeePct: num(env.PLATFORM_FEE_PERCENT, 7),
    usdBrl: num(env.USD_BRL_RATE, 5.5),
    stripePct: num(env.STRIPE_FEE_PERCENT, 0),
    stripeFixedBrl: num(env.STRIPE_FEE_FIXED_BRL, 0),
  };
}

export const stripeFeesConfigured = (cfg: MoneyConfig) => cfg.stripePct > 0 || cfg.stripeFixedBrl > 0;

export interface MoneyInput {
  plano: string;
  status: string;
  stripe_subscription_id: string | null;
  paid_month: number; // R$ que os clientes finais pagaram no mês
  paid_count_month: number; // quantas cobranças foram pagas no mês
  cost_month: number; // custo de IA do mês, em US$
}

export interface Money {
  paying: boolean;
  subscription: number;
  commission: number;
  aiCostBrl: number;
  stripeFees: number;
  margin: number;
}

/** Assinante pagante = não é teste, está ativo e tem assinatura no Stripe. */
export const isPaying = (t: Pick<MoneyInput, "plano" | "status" | "stripe_subscription_id">) =>
  t.plano !== "trial" && t.status === "ativo" && Boolean(t.stripe_subscription_id);

export function moneyFor(t: MoneyInput, cfg: MoneyConfig): Money {
  const paying = isPaying(t);
  const subscription = paying ? cfg.subscriptionBrl : 0;
  const commission = (t.paid_month * cfg.platformFeePct) / 100;
  const aiCostBrl = t.cost_month * cfg.usdBrl;
  // Nas cobranças dos clientes finais (destination charge) a taxa do Stripe sai da conta da
  // plataforma, então entra no cálculo junto com a taxa da própria assinatura.
  const stripeFees =
    (paying ? (subscription * cfg.stripePct) / 100 + cfg.stripeFixedBrl : 0) +
    (t.paid_month * cfg.stripePct) / 100 +
    t.paid_count_month * cfg.stripeFixedBrl;
  return { paying, subscription, commission, aiCostBrl, stripeFees, margin: subscription + commission - aiCostBrl - stripeFees };
}

export function sumMoney(items: Money[]): Money {
  return items.reduce(
    (acc, m) => ({
      paying: acc.paying || m.paying,
      subscription: acc.subscription + m.subscription,
      commission: acc.commission + m.commission,
      aiCostBrl: acc.aiCostBrl + m.aiCostBrl,
      stripeFees: acc.stripeFees + m.stripeFees,
      margin: acc.margin + m.margin,
    }),
    { paying: false, subscription: 0, commission: 0, aiCostBrl: 0, stripeFees: 0, margin: 0 }
  );
}

/** Totais da plataforma no mês a partir de agregados do banco (equivale a somar moneyFor de cada técnico). */
export function moneyForTotals(
  t: { payingCount: number; paid: number; paidCount: number; costUsd: number },
  cfg: MoneyConfig
): Money {
  const subscription = t.payingCount * cfg.subscriptionBrl;
  const commission = (t.paid * cfg.platformFeePct) / 100;
  const aiCostBrl = t.costUsd * cfg.usdBrl;
  const stripeFees =
    t.payingCount * ((cfg.subscriptionBrl * cfg.stripePct) / 100 + cfg.stripeFixedBrl) +
    (t.paid * cfg.stripePct) / 100 +
    t.paidCount * cfg.stripeFixedBrl;
  return { paying: t.payingCount > 0, subscription, commission, aiCostBrl, stripeFees, margin: subscription + commission - aiCostBrl - stripeFees };
}

