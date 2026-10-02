export const metadata = {
  title: "PoolFluxData",
  description: "Assine o agente de WhatsApp para técnicos de piscina",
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
