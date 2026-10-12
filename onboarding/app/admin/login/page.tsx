import { notFound, redirect } from "next/navigation";

import { login } from "../actions";
import { adminEnabled, isAdmin } from "@/lib/admin-auth";

export const dynamic = "force-dynamic";

const ERRORS: Record<string, string> = {
  senha: "Senha incorreta.",
  bloqueado: "Muitas tentativas. Aguarde 15 minutos.",
};

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ erro?: string }>;
}) {
  if (!adminEnabled()) notFound();
  if (await isAdmin()) redirect("/admin");
  const { erro } = await searchParams;

  return (
    <>
      <h1>PoolFluxData — Admin</h1>
      {erro && ERRORS[erro] && <div className="msg err">{ERRORS[erro]}</div>}
      <form action={login} className="stack">
        <label>
          Senha
          <input type="password" name="senha" autoComplete="current-password" autoFocus required />
        </label>
        <button className="btn" type="submit">Entrar</button>
      </form>
    </>
  );
}
