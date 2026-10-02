"use client";

import { useState } from "react";

type Step = "form" | "otp" | "redirecting";

export default function AssinarPage() {
  const [step, setStep] = useState<Step>("form");
  const [nome, setNome] = useState("");
  const [telefone, setTelefone] = useState("");
  const [whatsappId, setWhatsappId] = useState("");
  const [code, setCode] = useState("");
  const [tenantId, setTenantId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function handleSendOtp(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await fetch("/api/otp/send", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ nome, telefone }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error ?? "falha ao enviar código");
      setWhatsappId(data.whatsappId);
      setStep("otp");
    } catch (err: any) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function handleVerifyOtp(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await fetch("/api/otp/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ whatsappId, code }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error ?? "código inválido");
      setTenantId(data.tenantId);
      setStep("redirecting");
      await goToCheckout(data.tenantId);
    } catch (err: any) {
      setError(err.message);
      setLoading(false);
    }
  }

  async function goToCheckout(id: string) {
    const res = await fetch("/api/stripe/checkout", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tenantId: id }),
    });
    const data = await res.json();
    if (!res.ok) {
      setError(data.error ?? "falha ao iniciar pagamento");
      setStep("otp");
      return;
    }
    window.location.href = data.url;
  }

  return (
    <main style={{ maxWidth: 420, margin: "60px auto", padding: 24 }}>
      <h1 style={{ fontSize: 24, marginBottom: 4 }}>PoolFluxData</h1>
      <p style={{ color: "#555", marginBottom: 24 }}>
        Assistente de WhatsApp para técnicos de piscina — R$ 49,90/mês
      </p>

      {error && (
        <div style={{ background: "#fee", color: "#900", padding: 12, borderRadius: 8, marginBottom: 16 }}>
          {error}
        </div>
      )}

      {step === "form" && (
        <form onSubmit={handleSendOtp}>
          <label style={{ display: "block", marginBottom: 12 }}>
            Nome
            <input
              required
              value={nome}
              onChange={(e) => setNome(e.target.value)}
              style={inputStyle}
              placeholder="Seu nome ou nome da empresa"
            />
          </label>
          <label style={{ display: "block", marginBottom: 16 }}>
            WhatsApp
            <input
              required
              value={telefone}
              onChange={(e) => setTelefone(e.target.value)}
              style={inputStyle}
              placeholder="(11) 99999-8888"
            />
          </label>
          <button type="submit" disabled={loading} style={buttonStyle}>
            {loading ? "Enviando código..." : "Receber código no WhatsApp"}
          </button>
        </form>
      )}

      {step === "otp" && (
        <form onSubmit={handleVerifyOtp}>
          <p style={{ marginBottom: 12 }}>
            Enviamos um código de 6 dígitos para o seu WhatsApp. Digite abaixo:
          </p>
          <label style={{ display: "block", marginBottom: 16 }}>
            Código
            <input
              required
              value={code}
              onChange={(e) => setCode(e.target.value)}
              style={inputStyle}
              placeholder="123456"
              maxLength={6}
            />
          </label>
          <button type="submit" disabled={loading} style={buttonStyle}>
            {loading ? "Confirmando..." : "Confirmar e ir para pagamento"}
          </button>
        </form>
      )}

      {step === "redirecting" && <p>Redirecionando para o pagamento...</p>}
    </main>
  );
}

const inputStyle: React.CSSProperties = {
  display: "block",
  width: "100%",
  padding: 10,
  marginTop: 4,
  borderRadius: 6,
  border: "1px solid #ccc",
  fontSize: 16,
  boxSizing: "border-box",
};

const buttonStyle: React.CSSProperties = {
  width: "100%",
  padding: 12,
  borderRadius: 6,
  border: "none",
  background: "#0ea5b8",
  color: "white",
  fontSize: 16,
  cursor: "pointer",
};
