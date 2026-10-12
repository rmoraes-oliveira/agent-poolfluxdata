import { cookies, headers } from "next/headers";
import { notFound, redirect } from "next/navigation";

import { adminEnabled, createSessionToken, SESSION_TTL_SECONDS, verifySessionToken } from "@/lib/admin-session";

// Autenticação do painel admin: uma senha (ADMIN_PASSWORD) troca por um cookie
// assinado com HMAC (ADMIN_SESSION_SECRET). Sem nenhuma das duas variáveis o painel
// inteiro responde 404, como se não existisse. Além disto, o Caddy e o Cloudflare
// Tunnel bloqueiam /admin para a internet: o acesso normal é local
// (http://localhost:3001/admin). Esta camada continua valendo se um dia a regra de
// borda for removida. A lógica pura (token, senha, bloqueio) está em admin-session.ts.

export {
  adminEnabled,
  clearFailures,
  isLockedOut,
  passwordMatches,
  registerFailure,
} from "@/lib/admin-session";

const COOKIE = "admin_session";

export async function loginOrigin(): Promise<string> {
  const forwarded = (await headers()).get("x-forwarded-for");
  return forwarded?.split(",")[0].trim() || "local";
}

export async function isAdmin(): Promise<boolean> {
  return verifySessionToken((await cookies()).get(COOKIE)?.value);
}

/** Use no topo de TODA página e server action do painel (o layout sozinho não basta). */
export async function requireAdmin(): Promise<void> {
  if (!adminEnabled()) notFound();
  if (!(await isAdmin())) redirect("/admin/login");
}

export async function startSession(): Promise<void> {
  const secure = (await headers()).get("x-forwarded-proto") === "https";
  (await cookies()).set(COOKIE, createSessionToken(), {
    httpOnly: true,
    sameSite: "strict",
    secure,
    path: "/admin",
    maxAge: SESSION_TTL_SECONDS,
  });
}

export async function endSession(): Promise<void> {
  (await cookies()).delete({ name: COOKIE, path: "/admin" });
}
