// Teste offline da autenticação do painel admin (sem Next rodando, sem banco):
//   cd onboarding && node --experimental-strip-types tests/admin-auth.test.mts
import assert from "node:assert/strict";

process.env.ADMIN_PASSWORD = "senha-de-teste";
process.env.ADMIN_SESSION_SECRET = "s".repeat(48);

const auth = await import("../lib/admin-session.ts");
const now = Date.now();

// habilitado só com senha + segredo de 32+ caracteres
assert.equal(auth.adminEnabled(), true);
process.env.ADMIN_SESSION_SECRET = "curto";
assert.equal(auth.adminEnabled(), false);
process.env.ADMIN_SESSION_SECRET = "s".repeat(48);
const semSenha = process.env.ADMIN_PASSWORD;
delete process.env.ADMIN_PASSWORD;
assert.equal(auth.adminEnabled(), false);
assert.equal(auth.passwordMatches(""), false);
process.env.ADMIN_PASSWORD = semSenha;

// senha
assert.equal(auth.passwordMatches("senha-de-teste"), true);
assert.equal(auth.passwordMatches("senha-de-teste "), false);
assert.equal(auth.passwordMatches(""), false);
assert.equal(auth.passwordMatches("x".repeat(10_000)), false);

// token: válido, expirado, adulterado, malformado
const token = auth.createSessionToken(now);
assert.equal(auth.verifySessionToken(token, now), true);
assert.equal(auth.verifySessionToken(token, now + 13 * 3600 * 1000), false, "expira em 12h");
const [expires, signature] = token.split(".");
assert.equal(auth.verifySessionToken(`${Number(expires) + 99999}.${signature}`, now), false, "validade alterada");
assert.equal(auth.verifySessionToken(`${expires}.${signature.slice(0, -2)}AA`, now), false, "assinatura alterada");
for (const bad of [undefined, "", "abc", ".", `${expires}.`, `.${signature}`, "9999999999.AAAA", "x.y.z"]) {
  assert.equal(auth.verifySessionToken(bad, now), false, String(bad));
}
// token assinado com outro segredo não vale
process.env.ADMIN_SESSION_SECRET = "z".repeat(48);
assert.equal(auth.verifySessionToken(token, now), false, "outro segredo");
process.env.ADMIN_SESSION_SECRET = "s".repeat(48);
assert.equal(auth.verifySessionToken(token, now), true);

// bloqueio por origem: 5 erros, e depois da janela libera
auth.resetFailuresForTest();
for (let i = 0; i < 4; i++) auth.registerFailure("a", now);
assert.equal(auth.isLockedOut("a", now), false);
auth.registerFailure("a", now);
assert.equal(auth.isLockedOut("a", now), true);
assert.equal(auth.isLockedOut("b", now), false, "outra origem não é afetada");
assert.equal(auth.isLockedOut("a", now + 16 * 60 * 1000), false, "libera após 15 min");
auth.clearFailures("a");

// limite global: trocar a origem a cada tentativa não escapa
auth.resetFailuresForTest();
for (let i = 0; i < 30; i++) auth.registerFailure(`origem-${i}`, now);
assert.equal(auth.isLockedOut("origem-nova", now), true, "global bloqueia qualquer origem");
assert.equal(auth.isLockedOut("origem-nova", now + 16 * 60 * 1000), false, "libera após 15 min");

console.log("OK — admin auth checks passed");
