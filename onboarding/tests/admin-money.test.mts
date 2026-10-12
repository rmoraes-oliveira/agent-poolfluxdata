// Teste offline da margem por técnico e do CSV:
//   cd onboarding && node --experimental-strip-types tests/admin-money.test.mts
import assert from "node:assert/strict";

const money = await import("../lib/admin-money.ts");
const csv = await import("../lib/admin-csv.ts");
const close = (a: number, b: number) => assert.ok(Math.abs(a - b) < 1e-9, `${a} != ${b}`);

// ── configuração ──────────────────────────────────────────────────────────────
let cfg = money.moneyConfig({});
assert.deepEqual(cfg, { subscriptionBrl: 99.9, platformFeePct: 7, usdBrl: 5.5, stripePct: 0, stripeFixedBrl: 0 });
assert.equal(money.stripeFeesConfigured(cfg), false);
cfg = money.moneyConfig({ SUBSCRIPTION_PRICE_BRL: "49,90", USD_BRL_RATE: "abc", STRIPE_FEE_PERCENT: "-3", PLATFORM_FEE_PERCENT: "" });
assert.deepEqual([cfg.subscriptionBrl, cfg.usdBrl, cfg.stripePct, cfg.platformFeePct], [49.9, 5.5, 0, 7], "vírgula decimal ok; inválido/negativo/vazio cai no padrão");

// ── margem ────────────────────────────────────────────────────────────────────
const base = money.moneyConfig({});
const payer = { plano: "basico", status: "ativo", stripe_subscription_id: "sub_1", paid_month: 1000, paid_count_month: 10, cost_month: 1 };
let m = money.moneyFor(payer, base);
assert.equal(m.paying, true);
close(m.subscription, 99.9); close(m.commission, 70); close(m.aiCostBrl, 5.5); close(m.stripeFees, 0);
close(m.margin, 99.9 + 70 - 5.5);

// com taxas do Stripe: 4% + R$ 0,50 na assinatura e em cada cobrança dos clientes
const fee = money.moneyConfig({ STRIPE_FEE_PERCENT: "4", STRIPE_FEE_FIXED_BRL: "0.5" });
assert.equal(money.stripeFeesConfigured(fee), true);
m = money.moneyFor(payer, fee);
close(m.stripeFees, 99.9 * 0.04 + 0.5 + 1000 * 0.04 + 10 * 0.5);
close(m.margin, 99.9 + 70 - 5.5 - m.stripeFees);

// teste, suspenso e sem assinatura NÃO geram receita de assinatura, mas o custo de IA existe (margem negativa)
for (const t of [
  { ...payer, plano: "trial" },
  { ...payer, status: "suspenso" },
  { ...payer, stripe_subscription_id: null },
]) {
  m = money.moneyFor({ ...t, paid_month: 0, paid_count_month: 0, cost_month: 2 }, fee);
  assert.equal(m.paying, false); close(m.subscription, 0); close(m.margin, -11);
}
// a comissão das cobranças existe mesmo sem assinatura paga (ex.: teste cujo cliente pagou)
close(money.moneyFor({ ...payer, plano: "trial", cost_month: 0 }, base).commission, 70);

const total = money.sumMoney([money.moneyFor(payer, base), money.moneyFor({ ...payer, plano: "trial" }, base)]);
close(total.margin, (99.9 + 70 - 5.5) + (70 - 5.5)); assert.equal(total.paying, true);
assert.equal(money.sumMoney([]).margin, 0);

// ── CSV ───────────────────────────────────────────────────────────────────────
assert.equal(csv.csvCell(null), ""); assert.equal(csv.csvCell(undefined), "");
assert.equal(csv.csvCell(12), "12"); assert.equal(csv.csvCell(1234.5), "1234,5"); assert.equal(csv.csvCell(0.001234), "0,0012");
assert.equal(csv.csvCell(NaN), ""); assert.equal(csv.csvCell(-3.25), "-3,25", "número negativo NÃO é texto: sem apóstrofo");
assert.equal(csv.csvCell(true), "sim"); assert.equal(csv.csvCell(false), "não");
assert.equal(csv.csvCell("João"), "João");
assert.equal(csv.csvCell('a;b'), '"a;b"'); assert.equal(csv.csvCell('diz "oi"'), '"diz ""oi"""'); assert.equal(csv.csvCell("l1\nl2"), '"l1\nl2"');
// CSV injection: texto que o Excel leria como fórmula ganha apóstrofo
for (const evil of ["=SOMA(A1)", "+55 19 99999", "-2+3", "@cmd", "\tx", '=HYPERLINK("http://x";"y")']) {
  assert.ok(csv.csvCell(evil).replace(/^"/, "").startsWith("'"), evil);
}
assert.equal(csv.csvCell("a=b"), "a=b", "só vale no início da célula");
assert.equal(csv.csvCell(new Date("2026-10-31T01:30:00Z")), "30/10/2026, 22:30", "data no fuso de São Paulo");

const out = csv.toCsv(["Nome", "Valor"], [["Ana; Silva", 1.5], ["=1+1", 2]]);
assert.ok(out.startsWith("﻿"), "BOM para o Excel");
assert.equal(out, '﻿Nome;Valor\r\n"Ana; Silva";1,5\r\n\'=1+1;2\r\n');

// ── totais == soma por técnico (com e sem taxas do Stripe) ──────────────────────
for (const c of [base, fee]) {
  const tenants = [
    payer,
    { ...payer, paid_month: 250, paid_count_month: 3, cost_month: 0.4 },
    { ...payer, plano: "trial", paid_month: 80, paid_count_month: 1, cost_month: 1.2 },
    { ...payer, status: "suspenso", paid_month: 0, paid_count_month: 0, cost_month: 0 },
  ];
  const each = money.sumMoney(tenants.map((t) => money.moneyFor(t, c)));
  const totals = money.moneyForTotals({
    payingCount: tenants.filter(money.isPaying).length,
    paid: tenants.reduce((a, t) => a + t.paid_month, 0),
    paidCount: tenants.reduce((a, t) => a + t.paid_count_month, 0),
    costUsd: tenants.reduce((a, t) => a + t.cost_month, 0),
  }, c);
  for (const key of ["subscription", "commission", "aiCostBrl", "stripeFees", "margin"] as const) close(totals[key], each[key]);
}

console.log("OK — admin money/csv checks passed");
