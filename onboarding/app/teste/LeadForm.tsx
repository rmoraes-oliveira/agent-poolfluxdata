"use client";

import { useState } from "react";

const FAIXAS = ["1-10", "11-30", "31-60", "60+"];

// Formata como (11) 99999-8888 enquanto digita.
function maskPhone(value: string): string {
  const d = value.replace(/\D/g, "").slice(0, 11);
  if (d.length <= 2) return d;
  if (d.length <= 6) return `(${d.slice(0, 2)}) ${d.slice(2)}`;
  if (d.length <= 10) return `(${d.slice(0, 2)}) ${d.slice(2, 6)}-${d.slice(6)}`;
  return `(${d.slice(0, 2)}) ${d.slice(2, 7)}-${d.slice(7)}`;
}

export default function LeadForm() {
  const [nome, setNome] = useState("");
  const [telefone, setTelefone] = useState("");
  const [cidade, setCidade] = useState("");
  const [nClientes, setNClientes] = useState("");
  const [site, setSite] = useState(""); // isca anti-robô
  const [accepted, setAccepted] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  const valid = nome.trim().length >= 2 && telefone.replace(/\D/g, "").length >= 10 && accepted;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const params = new URLSearchParams(window.location.search);
      const res = await fetch("/api/leads", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          nome, telefone, cidade, nClientes, site,
          consentimento: accepted,
          origem: params.get("utm_source") || params.get("ref") || "",
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setError(data.error ?? "Não foi possível enviar agora. Tente novamente.");
        return;
      }
      setDone(true);
    } catch {
      setError("Sem conexão. Tente novamente.");
    } finally {
      setLoading(false);
    }
  }

  if (done) {
    return (
      <div className="formcard">
        <div className="center-note">
          <h2>Pedido recebido! 🎉</h2>
          <p className="sub">
            Vamos analisar e chamar você no WhatsApp <strong>{telefone}</strong> para liberar os seus 14 dias de teste.
            Fique de olho nas mensagens.
          </p>
        </div>
      </div>
    );
  }

  return (
    <form className="formcard" onSubmit={submit}>
      <h2>Quero testar por 14 dias</h2>
      <p className="sub">Deixe seus dados e liberamos 14 dias de acesso de teste, sem custo e sem cartão.</p>
      {error && <div className="alert" role="alert">{error}</div>}
      <label className="field">
        <span>Seu nome</span>
        <input className="input" required autoComplete="name" value={nome} onChange={(e) => setNome(e.target.value)} />
      </label>
      <label className="field">
        <span>WhatsApp (com DDD)</span>
        <input className="input" required type="tel" inputMode="tel" autoComplete="tel-national"
          value={telefone} onChange={(e) => setTelefone(maskPhone(e.target.value))} placeholder="(11) 99999-8888" />
      </label>
      <label className="field">
        <span>Cidade <small>(opcional)</small></span>
        <input className="input" autoComplete="address-level2" value={cidade} onChange={(e) => setCidade(e.target.value)} />
      </label>
      <label className="field">
        <span>Quantos clientes de piscina você atende? <small>(opcional)</small></span>
        <select className="input" value={nClientes} onChange={(e) => setNClientes(e.target.value)}>
          <option value="">Selecione</option>
          {FAIXAS.map((f) => <option key={f} value={f}>{f}</option>)}
        </select>
      </label>
      {/* Isca: escondida de quem usa o site, preenchida por robôs. */}
      <div aria-hidden="true" style={{ position: "absolute", left: -9999, height: 0, overflow: "hidden" }}>
        <label>Site <input tabIndex={-1} autoComplete="off" value={site} onChange={(e) => setSite(e.target.value)} /></label>
      </div>
      <label className="check">
        <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />
        <span>
          Concordo em ser contatado pelo WhatsApp sobre o teste e li a{" "}
          <a href="/privacidade" target="_blank">Política de Privacidade</a>.
        </span>
      </label>
      <button type="submit" className="btn btn-primary" disabled={loading || !valid}>
        {loading ? "Enviando…" : "Quero testar"}
      </button>
    </form>
  );
}
