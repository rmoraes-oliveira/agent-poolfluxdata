// Teste offline do mês de referência do painel:
//   cd onboarding && node --experimental-strip-types tests/admin-month.test.mts
import assert from "node:assert/strict";

const { parseMonth } = await import("../lib/admin-month.ts");
const at = (iso: string) => new Date(iso);

// padrão = mês atual, no fuso de São Paulo
let m = parseMonth(undefined, at("2026-10-12T15:00:00Z"));
assert.deepEqual([m.key, m.label, m.isCurrent, m.next], ["2026-10", "outubro de 2026", true, null]);
assert.equal(m.prev, "2026-09");

// 22h30 do dia 31 em São Paulo ainda é outubro, mesmo já sendo dia 1º de novembro em UTC
assert.equal(parseMonth(undefined, at("2026-11-01T01:30:00Z")).key, "2026-10");
// e 00h30 do dia 1º em São Paulo já é novembro
assert.equal(parseMonth(undefined, at("2026-11-01T03:30:00Z")).key, "2026-11");

// meses anteriores navegam nos dois sentidos, inclusive na virada do ano
const now = at("2026-10-12T15:00:00Z");
m = parseMonth("2026-01", now);
assert.deepEqual([m.key, m.prev, m.next, m.isCurrent, m.label], ["2026-01", "2025-12", "2026-02", false, "janeiro de 2026"]);
m = parseMonth("2025-12", now);
assert.deepEqual([m.prev, m.next], ["2025-11", "2026-01"]);

// valores inválidos, futuros ou muito antigos caem no mês atual (a tela nunca quebra)
for (const bad of ["", "abc", "2026-13", "2026-00", "2026-1", "26-10", "2026-10-01", "2999-01", "2026-11", "2023-12", "' or 1=1 --"]) {
  assert.equal(parseMonth(bad, now).key, "2026-10", bad);
}
// primeiro mês permitido não tem "anterior"
assert.equal(parseMonth("2024-01", now).prev, null);

console.log("OK — admin month checks passed");
