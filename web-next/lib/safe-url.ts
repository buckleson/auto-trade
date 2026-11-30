const HOSTS = ["www.bybit.com", "testnet.bybit.com", "platform.openai.com", "console.anthropic.com", "aistudio.google.com", "console.mistral.ai"];
// the last four are the LLM providers' key pages (components/Modals.tsx)

/**
 * Returns `u` only if it is an https Bybit API-management or LLM key-page URL, otherwise `fallback`.
 * Accepts: https, no username/password, hostname in {www.bybit.com, testnet.bybit.com}.
 *
 * Cases (input -> result):
 *   "javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,x"  -> fallback
 *   "http://www.bybit.com/x"                                          -> fallback (not https)
 *   "https://evil.com"                                                -> fallback
 *   "https://www.bybit.com@evil.com"                                  -> fallback (host evil.com)
 *   "https://evil.com@www.bybit.com"                                  -> fallback (username set)
 *   "https://www.bybit.com.evil.com"                                  -> fallback
 *   "https://www.bybіt.com" (Cyrillic i, IDN/punycode host)           -> fallback
 *   "", null, undefined, 123, "/x" (relative)                         -> fallback
 *   "https://testnet.bybit.com/app/user/api-management"               -> itself
 */
export function safeKeysUrl(u: unknown, fallback: string): string {
  if (typeof u !== "string") return fallback;
  try {
    const p = new URL(u);
    return p.protocol === "https:" && !p.username && !p.password && HOSTS.includes(p.hostname) ? u : fallback;
  } catch {
    return fallback;
  }
}
