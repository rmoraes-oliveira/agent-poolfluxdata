import crypto from "node:crypto";

// Leitura de objetos do armazenamento S3 (Garage) para exibir as fotos das visitas no
// painel admin. A assinatura AWS Signature V4 é feita à mão com node:crypto para não
// trazer o SDK da AWS só para um GET. O cliente nunca informa a chave do objeto: o painel
// busca a chave no banco pela visita (ver app/admin/foto).

export interface SignInput {
  method: string;
  host: string;
  path: string; // já codificado, começando com "/"
  query?: string; // já canônico ("a=1&b=2") ou ""
  headers?: Record<string, string>; // além de host, x-amz-content-sha256 e x-amz-date
  region: string;
  service: string;
  accessKey: string;
  secretKey: string;
  now: Date;
  payloadHash?: string;
}

const EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855";

const sha256 = (value: string) => crypto.createHash("sha256").update(value).digest("hex");
const hmac = (key: Buffer | string, value: string) => crypto.createHmac("sha256", key).update(value).digest();

export function signV4(input: SignInput): { authorization: string; amzDate: string; headers: Record<string, string> } {
  const amzDate = input.now.toISOString().replace(/[:-]|\.\d{3}/g, ""); // 20130524T000000Z
  const dateStamp = amzDate.slice(0, 8);
  const payloadHash = input.payloadHash ?? EMPTY_SHA256;

  const headers: Record<string, string> = {
    ...Object.fromEntries(Object.entries(input.headers ?? {}).map(([k, v]) => [k.toLowerCase(), v.trim()])),
    host: input.host,
    "x-amz-content-sha256": payloadHash,
    "x-amz-date": amzDate,
  };
  const names = Object.keys(headers).sort();
  const canonicalHeaders = names.map((n) => `${n}:${headers[n]}\n`).join("");
  const signedHeaders = names.join(";");

  const canonicalRequest = [
    input.method, input.path, input.query ?? "", canonicalHeaders, signedHeaders, payloadHash,
  ].join("\n");
  const scope = `${dateStamp}/${input.region}/${input.service}/aws4_request`;
  const stringToSign = ["AWS4-HMAC-SHA256", amzDate, scope, sha256(canonicalRequest)].join("\n");

  const kDate = hmac(`AWS4${input.secretKey}`, dateStamp);
  const kRegion = hmac(kDate, input.region);
  const kService = hmac(kRegion, input.service);
  const kSigning = hmac(kService, "aws4_request");
  const signature = crypto.createHmac("sha256", kSigning).update(stringToSign).digest("hex");

  return {
    authorization: `AWS4-HMAC-SHA256 Credential=${input.accessKey}/${scope}, SignedHeaders=${signedHeaders}, Signature=${signature}`,
    amzDate,
    headers,
  };
}

const encodeKey = (key: string) => key.split("/").map((s) => encodeURIComponent(s)).join("/");

/** Busca um objeto do bucket de mídia. Devolve null se não existir. */
export async function getObject(key: string): Promise<{ body: ArrayBuffer; contentType: string } | null> {
  const endpoint = new URL(process.env.S3_ENDPOINT_URL!);
  const bucket = process.env.S3_BUCKET ?? "poolfluxdata-media";
  const path = `/${bucket}/${encodeKey(key)}`;
  const signed = signV4({
    method: "GET",
    host: endpoint.host,
    path,
    region: process.env.S3_REGION ?? "garage",
    service: "s3",
    accessKey: process.env.S3_ACCESS_KEY!,
    secretKey: process.env.S3_SECRET_KEY!,
    now: new Date(),
  });

  const res = await fetch(`${endpoint.origin}${path}`, {
    headers: {
      "x-amz-date": signed.amzDate,
      "x-amz-content-sha256": signed.headers["x-amz-content-sha256"],
      authorization: signed.authorization,
    },
  });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`S3 GET falhou (${res.status})`);
  return { body: await res.arrayBuffer(), contentType: res.headers.get("content-type") ?? "application/octet-stream" };
}
