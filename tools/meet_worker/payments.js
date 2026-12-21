// Payment for licence packs (owner 2026-12-21: no real payment yet — no ФОП; the foundation only).
//
// A provider is one object in PROVIDERS; the worker's var PAYMENT_PROVIDER names the one in use (none = the stub).
// A real provider (monobank acquiring likely) adds ONE module with these two functions plus its secrets
// (npx wrangler secret put …), and one line here:
//
//   async start(env, order)   order = {id, email, pack, licences, price, currency}
//                             → {url}  the provider's own payment page (the station opens it in the browser and
//                                      never sees card data) | {error}
//   async paid(request, env)  the provider's call to POST /v1/licence/paid/<name> after a payment
//                             → {ref, email, licences} once the provider's signature is checked | null (refused)
//
// The ledger (licence.js credit) adds the licences once per ref, whatever the provider repeats.

const stub = {
  enabled: false,
  async start() {
    return { error: "payment" };
  },
  async paid() {
    return null;
  },
};

const PROVIDERS = { none: stub };

export function provider(env) {
  const name = String((env && env.PAYMENT_PROVIDER) || "none");
  const chosen = PROVIDERS[name];
  return chosen ? { name, ...chosen } : { name: "none", ...stub };
}
