import Link from "next/link";

import { logout } from "../actions";
import { requireAdmin } from "@/lib/admin-auth";

export const dynamic = "force-dynamic";

export default async function PainelLayout({ children }: { children: React.ReactNode }) {
  await requireAdmin();
  return (
    <>
      <nav className="bar">
        <span className="brand">PoolFlux · Admin</span>
        <Link href="/admin">Técnicos</Link>
        <Link href="/admin/leads">Interessados</Link>
        <Link href="/admin/testes">Testes</Link>
        <Link href="/admin/trials/new">Novo acesso de teste</Link>
        <Link href="/admin/auditoria">Auditoria</Link>
        <form action={logout}>
          <button className="btn ghost" type="submit">Sair</button>
        </form>
      </nav>
      {children}
    </>
  );
}
