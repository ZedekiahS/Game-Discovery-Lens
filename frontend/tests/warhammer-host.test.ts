// @vitest-environment node
import { expect, it } from "vitest";
import { allowScan } from "../warhammerHost.mjs";

const request = {
  method: "GET", url: "/__local/warhammer-mods",
  socket: { remoteAddress: "127.0.0.1" },
  headers: { host: "localhost:5173", origin: "http://localhost:5173", "sec-fetch-site": "same-origin" },
};

it.each([
  ["127.0.0.1", "localhost:5173", "http://localhost:5173"],
  ["::1", "[::1]:4173", "https://[::1]:4173"],
  ["::ffff:127.0.0.1", "127.0.0.1", "http://127.0.0.1"],
])("accepts a local same-origin scan from %s to %s", (remoteAddress, host, origin) => {
  expect(allowScan({ ...request, socket: { remoteAddress }, headers: { ...request.headers, host, origin } })).toBe(true);
});

it("accepts a local GET when the browser omits optional fetch metadata", () => {
  expect(allowScan({ ...request, headers: { host: "localhost:5173" } })).toBe(true);
});

it.each([
  { method: "POST" }, { method: "OPTIONS" },
  { url: "/__local/other" }, { url: "/__local/warhammer-mods?profile=other" },
  { socket: { remoteAddress: "192.168.1.12" } }, { socket: { remoteAddress: "2001:db8::1" } },
  { socket: { remoteAddress: "::ffff:192.168.1.12" } },
  { headers: {} }, { headers: { host: "localhost.example:5173" } }, { headers: { host: "0.0.0.0:5173" } },
  { headers: { ...request.headers, origin: "http://localhost:5174" } },
  { headers: { ...request.headers, origin: "https://example.org" } },
  { headers: { ...request.headers, origin: "null" } },
  { headers: { ...request.headers, "sec-fetch-site": "same-site" } },
  { headers: { ...request.headers, "sec-fetch-site": "cross-site" } },
])("rejects requests outside the local scan boundary (%j)", (overrides) => {
  expect(allowScan({ ...request, ...overrides })).toBe(false);
});
