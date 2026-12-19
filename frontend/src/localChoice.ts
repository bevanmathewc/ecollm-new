/**
 * Small display choices kept on this device. Cookies rather than localStorage:
 * the desktop app picks a new port each launch, and localStorage is per port.
 * Never use this for message text, credentials or anything sensitive.
 */
const YEAR = 60 * 60 * 24 * 365;

export function readChoice(name: string): string | null {
  const prefix = `${name}=`;
  const found = document.cookie
    .split("; ")
    .find((item) => item.startsWith(prefix));
  if (!found) return null;
  try {
    return decodeURIComponent(found.slice(prefix.length));
  } catch {
    return null;
  }
}

export function saveChoice(name: string, value: string): void {
  document.cookie = `${name}=${encodeURIComponent(value)}; Max-Age=${YEAR}; Path=/; SameSite=Strict`;
}
