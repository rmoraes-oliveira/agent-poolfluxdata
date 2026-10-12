import Link from "next/link";

const TABS = [
  ["", "Resumo"],
  ["clientes", "Clientes"],
  ["piscinas", "Piscinas"],
  ["visitas", "Visitas"],
  ["cobrancas", "Cobranças"],
  ["conversas", "Conversas"],
  ["execucoes", "Execuções"],
] as const;

export default function Tabs({ id, nome, active }: { id: string; nome: string; active: string }) {
  return (
    <>
      <p><Link href="/admin">← Técnicos</Link> · <strong>{nome}</strong></p>
      <nav className="bar" style={{ gap: 14, flexWrap: "wrap" }}>
        {TABS.map(([slug, label]) => (
          <Link key={slug} href={`/admin/tenants/${id}${slug ? `/${slug}` : ""}`}
            style={slug === active ? { fontWeight: 700, textDecoration: "underline" } : undefined}>
            {label}
          </Link>
        ))}
      </nav>
    </>
  );
}
