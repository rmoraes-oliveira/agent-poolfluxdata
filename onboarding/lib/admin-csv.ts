// CSV para abrir no Excel/Planilhas em português: separador ";" e decimal com vírgula, UTF-8 com BOM
// (sem ele o Excel quebra os acentos) e linhas CRLF. Células de texto que o Excel interpretaria como
// fórmula (começam com = + - @) ganham um apóstrofo na frente (CSV injection).

const FORMULA_START = /^[=+\-@\t\r]/;

function formatDate(value: Date): string {
  return value.toLocaleString("pt-BR", {
    timeZone: "America/Sao_Paulo",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function csvCell(value: unknown): string {
  if (value === null || value === undefined) return "";
  let text: string;
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return "";
    text = (Number.isInteger(value) ? String(value) : value.toFixed(4).replace(/0+$/, "").replace(/\.$/, "")).replace(".", ",");
    return text;
  }
  if (typeof value === "boolean") return value ? "sim" : "não";
  if (value instanceof Date) text = formatDate(value);
  else text = String(value);

  if (FORMULA_START.test(text)) text = `'${text}`;
  return /[;"\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

export function toCsv(headers: string[], rows: unknown[][]): string {
  const lines = [headers, ...rows].map((row) => row.map(csvCell).join(";"));
  return `﻿${lines.join("\r\n")}\r\n`;
}
