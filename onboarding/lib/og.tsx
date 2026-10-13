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
          <div style={{ width: 28, height: 28, borderRadius: 14, background: "#30d5c8", marginRight: 16 }} />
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
