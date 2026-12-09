// Firebase's error codes in words.
import { t, type Key } from "../i18n";

const MESSAGES: Record<string, Key> = {
  // One message for a wrong email or password: it mustn't say which.
  "auth/invalid-credential": "auth_wrong",
  "auth/wrong-password": "auth_wrong",
  "auth/user-not-found": "auth_wrong",
  "auth/weak-password": "auth_weak",
  "auth/password-does-not-meet-requirements": "auth_weak",
  "auth/invalid-email": "auth_email",
  "auth/invalid-action-code": "auth_link_bad",
  "auth/expired-action-code": "auth_link_bad",
  "auth/too-many-requests": "auth_slow",
  "auth/operation-not-allowed": "auth_unavailable",
  "auth/requires-recent-login": "auth_recent",
};

export function authMessage(error: unknown): string {
  const code = (error as { code?: string }).code ?? "";
  const key = MESSAGES[code];
  return key ? t(key) : (error as Error).message;
}
