// Who is signed in, and the token every API request carries.
//
// - With the Firebase web config set (VITE_FIREBASE_*), sign-in is Google or
//   a link emailed to you (no password; one can be set afterwards on the
//   Account page) through Firebase Auth; requests carry the Firebase ID
//   token, refreshed by the SDK as it nears expiry.
// - Without it, or on the dev server (see USES_FIREBASE), you sign in by
//   typing an email: requests carry "dev:<email>", which only a backend
//   with CANVAS_DEV_AUTH=1 (local only) accepts.
//
// After signing in the app asks /api/me; a 403 (an unverified email) shows
// "verify your email" instead of the app.
import { initializeApp } from "firebase/app";
import {
  GoogleAuthProvider,
  deleteUser,
  getAdditionalUserInfo,
  browserLocalPersistence,
  browserPopupRedirectResolver,
  browserSessionPersistence,
  indexedDBLocalPersistence,
  initializeAuth,
  isSignInWithEmailLink,
  onIdTokenChanged,
  sendEmailVerification,
  sendSignInLinkToEmail,
  signInWithEmailAndPassword,
  signInWithEmailLink,
  signInWithPopup,
  updatePassword,
  verifyBeforeUpdateEmail,
  signOut as firebaseSignOut,
  type Auth,
} from "firebase/auth";
import { create } from "zustand";
import { APP_NAME } from "./appName";
import { sourceQuery, trackSignup } from "./analytics";

const env = import.meta.env;
const firebaseConfig = {
  apiKey: env.VITE_FIREBASE_API_KEY as string | undefined,
  authDomain: env.VITE_FIREBASE_AUTH_DOMAIN as string | undefined,
  projectId: env.VITE_FIREBASE_PROJECT_ID as string | undefined,
  storageBucket: env.VITE_FIREBASE_STORAGE_BUCKET as string | undefined,
  messagingSenderId: env.VITE_FIREBASE_MESSAGING_SENDER_ID as string | undefined,
  appId: env.VITE_FIREBASE_APP_ID as string | undefined,
};

/** Google sign-in through Firebase; otherwise the local dev sign-in. The
    dev server (`npm run dev`) uses the dev sign-in unless
    VITE_FIREBASE_IN_DEV=1, so local work needs no Firebase setup in the
    backend; production builds always use Firebase. */
export const USES_FIREBASE =
  Boolean(firebaseConfig.apiKey) && (!env.DEV || env.VITE_FIREBASE_IN_DEV === "1");

const DEV_KEY = "flowui.dev-email";

export type AuthState =
  /** Finding out whether a sign-in is remembered. */
  | { status: "loading" }
  /** `link`: opened by a sign-in link that needs its email typed ("confirm")
      or no longer works ("failed"). */
  | { status: "signed_out"; error?: string; link?: "confirm" | "failed" }
  /** Signed in; `allowed` once /api/me has said yes (false: no access). */
  | { status: "signed_in"; uid?: string; email: string; allowed: boolean | null };

interface AuthStore {
  state: AuthState;
  signIn(devEmail?: string): Promise<void>;
  signOut(): Promise<void>;
  setAllowed(allowed: boolean): void;
}

let firebaseAuth: Auth | null = null;

function auth(): Auth {
  if (!firebaseAuth) throw new Error("Sign-in isn't set up here.");
  return firebaseAuth;
}

// The address a sign-in link was asked for in this browser, so clicking it
// here needs no retyping.
const LINK_EMAIL_KEY = "flowui.signInEmail";

/** The sign-in link this page was opened with, until it is used or dropped. */
let emailLink: string | null = null;

/** Email a link that signs in, creating the account if there is none; the
    email is written in `language`. */
export async function sendSignInLink(email: string, language: string): Promise<void> {
  // Firebase names Chinese by region.
  auth().languageCode = language === "zh" ? "zh-CN" : language;
  await sendSignInLinkToEmail(auth(), email, {
    // The campaign tags go along: the link may open in another browser.
    url: `${location.origin}/${sourceQuery()}`,
    handleCodeInApp: true,
  });
  localStorage.setItem(LINK_EMAIL_KEY, email);
}

/** Sign in with the link this page was opened with, sent to `email`. */
export async function finishLinkSignIn(email: string): Promise<void> {
  if (!emailLink) return;
  const result = await signInWithEmailLink(auth(), email, emailLink);
  forgetLink();
  if (getAdditionalUserInfo(result)?.isNewUser) trackSignup(result.user.uid);
}

/** Done with the link: take it out of the address bar. */
function forgetLink(): void {
  emailLink = null;
  localStorage.removeItem(LINK_EMAIL_KEY);
  history.replaceState(null, "", location.pathname + location.hash);
}

/** Leave a sign-in link unused (back to the ordinary sign-in). */
export function dropLink(): void {
  forgetLink();
  useAuth.setState({ state: { status: "signed_out" } });
}

export async function signInWithEmail(email: string, password: string): Promise<void> {
  await signInWithEmailAndPassword(auth(), email, password);
}

/** Give the account a password (or a new one); Firebase asks for a recent
    sign-in first. */
export async function setPassword(password: string): Promise<void> {
  const user = auth().currentUser;
  if (user) await updatePassword(user, password);
}

export async function resendVerification(): Promise<void> {
  const user = auth().currentUser;
  if (user) await sendEmailVerification(user);
}

/** After the link was clicked: a fresh token says the email is verified. */
export async function refreshSignIn(): Promise<void> {
  const user = auth().currentUser;
  if (!user) return;
  await user.reload();
  await user.getIdToken(true);
  location.reload();
}

/** Remove the Firebase sign-in (after the server has deleted the account,
    which needed a recent sign-in, as Firebase does). */
export async function removeSignIn(): Promise<void> {
  const user = firebaseAuth?.currentUser;
  if (user) await deleteUser(user);
}

/** Add an email to an account made by phone number: it takes effect when its
    link is clicked. */
export async function addEmail(email: string): Promise<void> {
  const user = auth().currentUser;
  if (user) await verifyBeforeUpdateEmail(user, email);
}

let devEmail: string | null = null;

export const useAuth = create<AuthStore>()((set, get) => ({
  state: { status: "loading" },
  async signIn(email) {
    if (firebaseAuth) {
      try {
        const result = await signInWithPopup(
          firebaseAuth, new GoogleAuthProvider(), browserPopupRedirectResolver,
        );
        // Google serves both "sign in" and "sign up": only a new account counts.
        if (getAdditionalUserInfo(result)?.isNewUser) trackSignup(result.user.uid);
      } catch (error) {
        const code = (error as { code?: string }).code ?? "";
        // Closing the popup isn't an error worth showing.
        if (code !== "auth/popup-closed-by-user" && code !== "auth/cancelled-popup-request") {
          set({ state: { status: "signed_out", error: (error as Error).message } });
        }
      }
      return;
    }
    const cleaned = (email ?? "").trim().toLowerCase();
    if (!cleaned.includes("@")) return;
    devEmail = cleaned;
    try {
      localStorage.setItem(DEV_KEY, cleaned);
    } catch {
      // only a convenience
    }
    set({ state: { status: "signed_in", email: cleaned, allowed: null } });
  },
  async signOut() {
    document.title = APP_NAME;
    if (firebaseAuth) {
      await firebaseSignOut(firebaseAuth);
    } else {
      devEmail = null;
      try {
        localStorage.removeItem(DEV_KEY);
      } catch {
        // only a convenience
      }
      set({ state: { status: "signed_out" } });
    }
  },
  setAllowed(allowed) {
    const state = get().state;
    if (state.status === "signed_in") set({ state: { ...state, allowed } });
  },
}));

/** The Authorization header value for an API request, or null if signed out. */
export async function authHeader(): Promise<string | null> {
  if (firebaseAuth) {
    const user = firebaseAuth.currentUser;
    return user ? `Bearer ${await user.getIdToken()}` : null;
  }
  return devEmail ? `Bearer dev:${devEmail}` : null;
}

/** The API said the sign-in is no longer valid: back to the sign-in page. */
export function signedOutByServer(): void {
  const { state } = useAuth.getState();
  if (state.status !== "signed_in") return;
  void useAuth.getState().signOut();
}

async function openedByLink(): Promise<void> {
  const confirm = () => useAuth.setState({ state: { status: "signed_out", link: "confirm" } });
  const email = localStorage.getItem(LINK_EMAIL_KEY);
  if (!email) return confirm();
  try {
    await finishLinkSignIn(email);
  } catch (error) {
    // Another address than the link was sent to: ask which.
    if ((error as { code?: string }).code === "auth/invalid-email") return confirm();
    forgetLink();
    // Someone still signed in stays so.
    if (!auth().currentUser) {
      useAuth.setState({ state: { status: "signed_out", link: "failed" } });
    }
  }
}

/** Start listening for the remembered sign-in (once, before rendering). */
export function startAuth(): void {
  if (USES_FIREBASE) {
    // Keep Firebase's browser persistence order. Load the popup iframe only on Google sign-in.
    firebaseAuth = initializeAuth(initializeApp(firebaseConfig), {
      persistence: [indexedDBLocalPersistence, browserLocalPersistence, browserSessionPersistence],
    });
    if (isSignInWithEmailLink(firebaseAuth, location.href)) {
      emailLink = location.href;
      void openedByLink();
    }
    onIdTokenChanged(firebaseAuth, (user) => {
      const current = useAuth.getState().state;
      if (!user) {
        // While a link is being used, it says what to show.
        if (emailLink) return;
        useAuth.setState({ state: { status: "signed_out" } });
        return;
      }
      // An account made by phone number has no email until one is added.
      const who = user.email ?? user.phoneNumber ?? "";
      if (current.status !== "signed_in" || current.email !== who) {
        useAuth.setState({ state: { status: "signed_in", uid: user.uid, email: who, allowed: null } });
      }
    });
    return;
  }
  try {
    devEmail = localStorage.getItem(DEV_KEY);
  } catch {
    devEmail = null;
  }
  useAuth.setState({
    state: devEmail
      ? { status: "signed_in", email: devEmail, allowed: null }
      : { status: "signed_out" },
  });
}
