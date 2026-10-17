import { ImageResponse } from "next/og";

// Imagem de pré-visualização (1200x630) para quando o link é compartilhado no Facebook, WhatsApp, etc.
// Também serve como imagem do post: abra /teste/opengraph-image e salve.
export const OG_SIZE = { width: 1200, height: 630 };

export function ogImage(title: string, subtitle: string, badge?: string) {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%", height: "100%", display: "flex", flexDirection: "column", justifyContent: "space-between",
          padding: 72, color: "#f5f5f7",
          background: "linear-gradient(135deg, #0b1b2b 0%, #0a3d62 55%, #0a84ff 100%)",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", fontSize: 40, fontWeight: 700 }}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCA1MTIgNTEyIiB3aWR0aD0iNTEyIiBoZWlnaHQ9IjUxMiIgcm9sZT0iaW1nIiBhcmlhLWxhYmVsPSJQb29sRmx1eCI+CiAgPGRlZnM+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImJnIiB4MT0iMCIgeTE9IjAiIHgyPSIxIiB5Mj0iMSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCIgc3RvcC1jb2xvcj0iIzMwZDVjOCIvPgogICAgICA8c3RvcCBvZmZzZXQ9IjEiIHN0b3AtY29sb3I9IiMwYTg0ZmYiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8Y2xpcFBhdGggaWQ9ImJvbGhhIj4KICAgICAgPHBhdGggZD0iTTE1NiAxMThoMjAwYTU2IDU2IDAgMCAxIDU2IDU2djExOGE1NiA1NiAwIDAgMS01NiA1NkgyNThsLTcyIDYydi02MmgtMzBhNTYgNTYgMCAwIDEtNTYtNTZWMTc0YTU2IDU2IDAgMCAxIDU2LTU2eiIvPgogICAgPC9jbGlwUGF0aD4KICA8L2RlZnM+CiAgPHJlY3Qgd2lkdGg9IjUxMiIgaGVpZ2h0PSI1MTIiIHJ4PSIxMTYiIGZpbGw9InVybCgjYmcpIi8+CiAgPCEtLSBiYWzDo28gZGUgY29udmVyc2EgKFdoYXRzQXBwKSBjb20gYSDDoWd1YSBkYSBwaXNjaW5hIGRlbnRybyAtLT4KICA8cGF0aCBkPSJNMTU2IDExOGgyMDBhNTYgNTYgMCAwIDEgNTYgNTZ2MTE4YTU2IDU2IDAgMCAxLTU2IDU2SDI1OGwtNzIgNjJ2LTYyaC0zMGE1NiA1NiAwIDAgMS01Ni01NlYxNzRhNTYgNTYgMCAwIDEgNTYtNTZ6IiBmaWxsPSIjZmZmIi8+CiAgPGcgY2xpcC1wYXRoPSJ1cmwoI2JvbGhhKSIgZmlsbD0ibm9uZSIgc3Ryb2tlPSIjMGE4NGZmIiBzdHJva2Utd2lkdGg9IjIyIiBzdHJva2UtbGluZWNhcD0icm91bmQiPgogICAgPHBhdGggZD0iTTk2IDIxNGM0MC0zNCA4MCAzNCAxMjAgMHM4MCAzNCAxMjAgMCA1NiAxMiA4MCAwIiBvcGFjaXR5PSIuNDUiLz4KICAgIDxwYXRoIGQ9Ik05NiAyNjJjNDAtMzQgODAgMzQgMTIwIDBzODAgMzQgMTIwIDAgNTYgMTIgODAgMCIvPgogICAgPHBhdGggZD0iTTk2IDMxMGM0MC0zNCA4MCAzNCAxMjAgMHM4MCAzNCAxMjAgMCA1NiAxMiA4MCAwIiBvcGFjaXR5PSIuNDUiLz4KICA8L2c+Cjwvc3ZnPgo=" width={64} height={64} style={{ marginRight: 18 }} alt="" />
          PoolFlux
        </div>
        <div style={{ display: "flex", flexDirection: "column" }}>
          {badge && (
            <div style={{
              display: "flex", alignSelf: "flex-start", background: "#30d5c8", color: "#06222b",
              fontSize: 36, fontWeight: 800, padding: "10px 28px", borderRadius: 999, marginBottom: 28,
            }}>
              {badge}
            </div>
          )}
          <div style={{ fontSize: 76, fontWeight: 800, lineHeight: 1.05, letterSpacing: -2 }}>{title}</div>
          <div style={{ fontSize: 36, marginTop: 24, color: "#cfe3f5", lineHeight: 1.3 }}>{subtitle}</div>
        </div>
        <div style={{ display: "flex", fontSize: 30, color: "#9fc4e6" }}>
          Visitas, agenda e cobrança no WhatsApp · sem app, sem cartão
        </div>
      </div>
    ),
    OG_SIZE
  );
}
