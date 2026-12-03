/** Mirrors the backend RegisterRequest password rule so users see the error before submitting. */
export function validatePassword(pw: string): string | null {
  if (pw.length < 10) return "Use at least 10 characters.";
  if (pw.length > 72) return "Use at most 72 characters.";
  if (/^[A-Za-z]+$/.test(pw) || /^\d+$/.test(pw)) return "Mix letters with digits or symbols.";
  return null;
}
