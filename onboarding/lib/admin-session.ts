import crypto from "node:crypto";

// Lógica pura da autenticação do painel admin (sem Next): senha, token de sessão assinado
// e bloqueio de tentativas. Fica separada de admin-auth.ts para ser testável offline.

export const SESSION_TTL_SECONDS = 12 * 60 * 60;

const MAX_FAILURES = 5;
const WINDOW_MS = 15 * 60 * 1000;
// Tentativas de login por origem. Em memória: o app roda em um único processo, e
// reiniciar o container zera o contador (aceitável para este uso).
const failures = new Map<string, { count: number; resetAt: number }>();
// Limite global, independente da origem: x-forwarded-for é controlado por quem faz a
// requisição, então trocá-lo a cada tentativa escaparia do limite por origem.
const MAX_GLOBAL_FAILURES = 30;
const globalFailures = { count: 0, resetAt: 0 };

export function adminEnabled(): boolean {
  return Boolean(process.env.ADMIN_PASSWORD) && (process.env.ADMIN_SESSION_SECRET ?? "").length >= 32;
}

function hmac(value: string): string {
  return crypto.createHmac("sha256", process.env.ADMIN_SESSION_SECRET!).update(value).digest("base64url");
}

function safeEqual(a: string, b: string): boolean {
  const left = Buffer.from(a);
  const right = Buffer.from(b);
  return left.length === right.length && crypto.timingSafeEqual(left, right);
}

export function createSessionToken(now = Date.now()): string {
  const expires = String(Math.floor(now / 1000) + SESSION_TTL_SECONDS);
  return `${expires}.${hmac(expires)}`;
}

export function verifySessionToken(token: string | undefined, now = Date.now()): boolean {
  if (!token || !adminEnabled()) return false;
  const [expires, signature] = token.split(".");
  if (!expires || !signature || !/^\d+$/.test(expires)) return false;
  if (!safeEqual(signature, hmac(expires))) return false;
  return Number(expires) * 1000 > now;
}

export function passwordMatches(input: string): boolean {
  if (!adminEnabled()) return false;
  // Compara os digests (tamanho fixo), então o tempo não revela o tamanho da senha.
  const digest = (value: string) => crypto.createHash("sha256").update(value).digest("hex");
  return safeEqual(digest(input), digest(process.env.ADMIN_PASSWORD!));
}

export function isLockedOut(origin: string, now = Date.now()): boolean {
  if (globalFailures.resetAt > now && globalFailures.count >= MAX_GLOBAL_FAILURES) return true;
  const entry = failures.get(origin);
  if (!entry) return false;
  if (entry.resetAt <= now) {
    failures.delete(origin);
    return false;
  }
  return entry.count >= MAX_FAILURES;
}

export function registerFailure(origin: string, now = Date.now()): void {
  if (globalFailures.resetAt <= now) {
    globalFailures.count = 0;
    globalFailures.resetAt = now + WINDOW_MS;
  }
  globalFailures.count += 1;
  const entry = failures.get(origin);
  if (!entry || entry.resetAt <= now) {
    failures.set(origin, { count: 1, resetAt: now + WINDOW_MS });
  } else {
    entry.count += 1;
  }
}

export function clearFailures(origin: string): void {
  failures.delete(origin);
}

/** Só para teste: zera os contadores em memória. */
export function resetFailuresForTest(): void {
  failures.clear();
  globalFailures.count = 0;
  globalFailures.resetAt = 0;
}

