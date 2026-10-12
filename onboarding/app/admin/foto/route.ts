import { NextRequest, NextResponse } from "next/server";

import { audit } from "@/lib/admin-audit";
import { isAdmin } from "@/lib/admin-auth";
import { getVisitPhoto } from "@/lib/admin-data";
import { getObject } from "@/lib/s3";

export const dynamic = "force-dynamic";

// Foto de uma visita para o painel admin. O cliente só informa a visita e o índice; a chave
// do objeto vem do banco, então não dá para pedir um arquivo qualquer do bucket.
export async function GET(req: NextRequest) {
  if (!(await isAdmin())) return new NextResponse("não autorizado", { status: 401 });

  const visitId = req.nextUrl.searchParams.get("visita") ?? "";
  const index = Number(req.nextUrl.searchParams.get("i") ?? "0");
  const photo = await getVisitPhoto(visitId, index);
  if (!photo) return new NextResponse("não encontrada", { status: 404 });

  const object = await getObject(photo.key);
  if (!object) return new NextResponse("não encontrada", { status: 404 });
  await audit("ver_foto", photo.tenantId, `visita=${visitId} i=${index}`);

  // Só exibe como imagem se o armazenamento disser que é imagem; qualquer outra coisa vira
  // download, e nunca é interpretada pelo navegador.
  const isImage = object.contentType.startsWith("image/");
  return new NextResponse(object.body, {
    headers: {
      "content-type": isImage ? object.contentType : "application/octet-stream",
      ...(isImage ? {} : { "content-disposition": "attachment" }),
      "x-content-type-options": "nosniff",
      "content-security-policy": "default-src 'none'; sandbox",
      "cache-control": "private, no-store",
    },
  });
}
