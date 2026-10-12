// Teste offline do funil de testes:
//   cd onboarding && node --experimental-strip-types tests/admin-funnel.test.mts
import assert from "node:assert/strict";

const { funnel, trialState } = await import("../lib/admin-funnel.ts");
const now = new Date("2026-10-12T15:00:00Z");
const day = (n: number) => new Date(now.getTime() + n * 86_400_000);

const row = (over: Record<string, unknown>) => ({
  id: "x", nome: "n", whatsapp_id: null, plano: "trial", status: "ativo", created_at: day(-10),
  trial_ends_at: day(10), trial_converted_at: null, clients: 0, visits: 0, msgs: 0, cost_usd: 0, last_msg: null, ...over,
}) as any;

// classificação
assert.equal(trialState(row({}), now), "ativo");
assert.equal(trialState(row({ trial_ends_at: day(7) }), now), "vencendo", "até 7 dias");
assert.equal(trialState(row({ trial_ends_at: day(7.1) }), now), "ativo");
assert.equal(trialState(row({ trial_ends_at: day(-1) }), now), "vencido", "passou do prazo mesmo sem o scheduler ter suspendido");
assert.equal(trialState(row({ status: "suspenso", trial_ends_at: day(-1) }), now), "vencido");
assert.equal(trialState(row({ status: "suspenso", trial_ends_at: day(5) }), now), "vencido", "suspenso à mão conta como encerrado");
assert.equal(trialState(row({ plano: "basico", trial_converted_at: day(-2) }), now), "convertido");
assert.equal(trialState(row({ trial_ends_at: null }), now), "ativo", "sem prazo definido não vence");

// funil
const rows = [
  row({ id: "1" }),                                                        // ativo
  row({ id: "2", trial_ends_at: day(2) }),                                 // vencendo
  row({ id: "3", status: "suspenso", trial_ends_at: day(-3) }),            // vencido
  row({ id: "4", status: "suspenso", trial_ends_at: day(-8) }),            // vencido
  row({ id: "5", plano: "basico", created_at: day(-20), trial_converted_at: day(-10) }), // converteu em 10 dias
  row({ id: "6", plano: "basico", created_at: day(-12), trial_converted_at: day(-8) }),  // converteu em 4 dias
];
const f = funnel(rows, now);
assert.deepEqual([f.total, f.convertidos, f.ativos, f.vencendo, f.vencidos], [6, 2, 1, 1, 2]);
assert.equal(f.taxaGeral, 2 / 6);
assert.equal(f.taxaEncerrados, 2 / 4, "só os que já tiveram desfecho: 2 convertidos / (2 + 2 vencidos)");
assert.equal(f.diasAteConverter, 7);

// vazio e sem desfecho: sem divisão por zero
const empty = funnel([], now);
assert.deepEqual([empty.total, empty.taxaGeral, empty.taxaEncerrados, empty.diasAteConverter], [0, null, null, null]);
assert.equal(funnel([row({})], now).taxaEncerrados, null);

console.log("OK — admin funnel checks passed");
