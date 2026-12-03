// Browser storage can be unavailable (private mode, blocked site data); never let it crash the app.
// Prototype note: the access token is kept in localStorage. An httpOnly cookie session is the
// production hardening path and is tracked in docs/PROGRESS.md as technical debt.

const TOKEN_KEY = "nexusiq.token";
const ORG_KEY = "nexusiq.org";

function read(key: string): string | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key: string, value: string | null): void {
  try {
    if (typeof window === "undefined") return;
    if (value === null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, value);
  } catch {
    /* ignore */
  }
}

export const storage = {
  getToken: () => read(TOKEN_KEY),
  setToken: (t: string | null) => write(TOKEN_KEY, t),
  getOrg: () => read(ORG_KEY),
  setOrg: (o: string | null) => write(ORG_KEY, o),
};
