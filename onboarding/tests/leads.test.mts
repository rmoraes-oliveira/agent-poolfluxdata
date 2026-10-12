import assert from "node:assert/strict";

import { parseLead } from "../lib/leads.ts";

const ok = { nome: " Ana Silva ", telefone: "(11) 99999-8888", consentimento: true, nClientes: "11-30", cidade: "Campinas", origem: "insta" };

const a = parseLead(ok);
assert.ok(!("error" in a));
assert.deepEqual(a, { nome: "Ana Silva", national: "11999998888", cidade: "Campinas", nClientes: "11-30", origem: "insta" });

// 55 na frente é aceito e removido; fixo (8 dígitos) também.
assert.equal((parseLead({ ...ok, telefone: "+55 19 3234-5678" }) as { national: string }).national, "1932345678");
assert.equal((parseLead({ ...ok, telefone: "5511999998888" }) as { national: string }).national, "11999998888");

for (const telefone of ["", "123", "11 89999-8888", "00 99999-8888", "11 9999-88889999"]) {
  assert.ok("error" in (parseLead({ ...ok, telefone }) as object), telefone);
}
assert.ok("error" in (parseLead({ ...ok, nome: "A" }) as object));
assert.ok("error" in (parseLead({ ...ok, consentimento: "true" }) as object));
assert.ok("error" in (parseLead(null) as object));

// Faixa fora da lista vira null; origem perde caracteres estranhos.
const c = parseLead({ ...ok, nClientes: "999", origem: "<script>x" }) as { nClientes: string | null; origem: string };
assert.equal(c.nClientes, null);
assert.equal(c.origem, "scriptx");
console.log("OK — leads");
