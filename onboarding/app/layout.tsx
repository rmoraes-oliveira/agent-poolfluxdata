export const metadata = {
  // Base das URLs absolutas (imagem de pré-visualização ao compartilhar o link).
  metadataBase: new URL(process.env.APP_URL || "https://poolfluxdata.com"),
  title: "PoolFlux",
  description: "Assine o agente de WhatsApp para técnicos de piscina",
  openGraph: { siteName: "PoolFlux", locale: "pt_BR", type: "website" },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="pt-BR">
      <body style={{ fontFamily: "system-ui, sans-serif", margin: 0, background: "#f5f7f8" }}>
        {children}
      </body>
    </html>
  );
}
