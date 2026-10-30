import assert from "node:assert/strict";

import { cleanOrigin, trialWhatsappLink } from "../lib/whatsapp-link.ts";

assert.equal(
  trialWhatsappLink("+55 (27) 99999-8888", "IG"),
  "https://wa.me/5527999998888?text=Quero%20testar%20o%20PoolFlux%20por%2014%20dias%20%5Big%5D"
);
assert.ok(trialWhatsappLink("5527999998888")!.endsWith("%5Bsite%5D"));
assert.equal(trialWhatsappLink(undefined), null);
assert.equal(trialWhatsappLink("123"), null);
assert.equal(cleanOrigin("a b]<x>"), "abx");

console.log("whatsapp-link ok");
