export const brl = (v: number) =>
  v.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });

export const usd = (v: number) =>
  `US$ ${v.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: v < 1 ? 4 : 2 })}`;

export const int = (v: number) => v.toLocaleString("pt-BR");

export const dateTime = (v: Date | string | null) =>
  v
    ? new Date(v).toLocaleString("pt-BR", {
        timeZone: "America/Sao_Paulo",
        day: "2-digit",
        month: "2-digit",
        year: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "—";

export const dateOnly = (v: Date | string | null) =>
  v ? new Date(v).toLocaleDateString("pt-BR", { timeZone: "America/Sao_Paulo" }) : "—";

/** "5511999998888@c.us" -> "+55 11 99999-8888" */
export function phoneLabel(whatsappId: string | null): string {
  const d = (whatsappId ?? "").replace(/\D/g, "");
  if (d.length < 12) return whatsappId ?? "—";
  const rest = d.slice(4);
  return `+${d.slice(0, 2)} ${d.slice(2, 4)} ${rest.slice(0, rest.length - 4)}-${rest.slice(-4)}`;
}

const CHECKLIST_LABELS: Record<string, string> = {
  ph: "pH",
  cloro_livre: "cloro",
  alcalinidade: "alcalinidade",
};

/** {"ph": 7.3, "cloro_livre": 1.7, "limpeza_filtro": true} -> "pH 7,3 · cloro 1,7 · filtro limpo" */
export function checklistLabel(checklist: Record<string, unknown> | null): string {
  if (!checklist || Object.keys(checklist).length === 0) return "—";
  return Object.entries(checklist)
    .map(([key, value]) => {
      if (key === "limpeza_filtro") return value ? "filtro limpo" : "filtro não limpo";
      const label = CHECKLIST_LABELS[key] ?? key;
      return `${label} ${typeof value === "number" ? value.toLocaleString("pt-BR") : String(value)}`;
    })
    .join(" · ");
}
