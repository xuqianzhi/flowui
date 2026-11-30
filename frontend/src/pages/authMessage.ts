// Firebase's error codes in words.
import { t, type Key } from "../i18n";

const MESSAGES: Record<string, Key> = {
  // One message for a wrong email or password: it mustn't say which.
  "auth/invalid-credential": "auth_wrong",
  "auth/wrong-password": "auth_wrong",
  "auth/user-not-found": "auth_wrong",
  "auth/email-already-in-use": "auth_in_use",
  "auth/weak-password": "auth_weak",
  "auth/password-does-not-meet-requirements": "auth_weak",
  "auth/invalid-phone-number": "auth_phone",
  "auth/invalid-verification-code": "auth_code",
  "auth/too-many-requests": "auth_slow",
  "auth/operation-not-allowed": "auth_unavailable",
  "auth/requires-recent-login": "auth_recent",
  "auth/credential-already-in-use": "auth_phone_used",
  "auth/account-exists-with-different-credential": "auth_phone_used",
};

export function authMessage(error: unknown): string {
  const code = (error as { code?: string }).code ?? "";
  const key = MESSAGES[code];
  return key ? t(key) : (error as Error).message;
}
