// Valida o assinador SigV4 contra o exemplo oficial da AWS ("GET Object" com Range,
// docs.aws.amazon.com/AmazonS3/latest/API/sig-v4-header-based-auth.html):
//   cd onboarding && node --experimental-strip-types tests/s3-sign.test.mts
import assert from "node:assert/strict";

const { signV4 } = await import("../lib/s3.ts");

const signed = signV4({
  method: "GET",
  host: "examplebucket.s3.amazonaws.com",
  path: "/test.txt",
  headers: { range: "bytes=0-9" },
  region: "us-east-1",
  service: "s3",
  accessKey: "AKIAIOSFODNN7EXAMPLE",
  secretKey: "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
  now: new Date("2013-05-24T00:00:00Z"),
});

assert.equal(signed.amzDate, "20130524T000000Z");
assert.equal(
  signed.authorization,
  "AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request, " +
    "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date, " +
    "Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
);
console.log("OK — SigV4 signer matches the official AWS example");
