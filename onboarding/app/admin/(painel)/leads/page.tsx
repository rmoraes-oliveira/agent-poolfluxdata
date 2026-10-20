import { redirect } from "next/navigation";

// Tela unificada: as rotas antigas levam para a aba certa de /admin/funil (links e favoritos continuam valendo).
export default async function Antiga({ searchParams }: { searchParams: Promise<Record<string, string | undefined>> }) {
  const sp = await searchParams;
  const query = new URLSearchParams({ aba: "interessados" });
  for (const [k, v] of Object.entries(sp)) if (typeof v === "string" && k !== "aba") query.set(k, v);
  redirect(`/admin/funil?${query.toString()}`);
}
