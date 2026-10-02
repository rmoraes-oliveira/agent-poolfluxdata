export default function ConnectRetornoPage() {
  return (
    <main style={{ maxWidth: 420, margin: "60px auto", padding: 24, textAlign: "center" }}>
      <h1 style={{ fontSize: 24 }}>Cadastro de pagamentos recebido! 💳</h1>
      <p style={{ color: "#555", marginTop: 12 }}>
        Estamos confirmando seus dados com o Stripe — assim que estiver
        tudo certo, avisamos por WhatsApp e você já pode gerar cobranças
        para seus clientes. Pode voltar para lá.
      </p>
    </main>
  );
}
