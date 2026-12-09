// Who is signed in, and the token every API request carries.
//
// - With the Firebase web config set (VITE_FIREBASE_*), sign-in is Google,
//   email and password, or a phone number, through Firebase Auth; requests
//   carry the Firebase ID token, refreshed by the SDK as it nears expiry.
// - Without it, or on the dev server (see USES_FIREBASE), you sign in by
//   typing an email: requests carry "dev:<email>", which only a backend
//   with CANVAS_DEV_AUTH=1 (local only) accepts.
//
// After signing in the app asks /api/me; a 403 (an unverified email) shows
// "verify your email" instead of the app.
import { initializeApp } from "firebase/app";
import {
  GoogleAuthProvider,
  RecaptchaVerifier,
  createUserWithEmailAndPassword,
  deleteUser,
  getAdditionalUserInfo,
  getAuth,
  linkWithPhoneNumber,
  onIdTokenChanged,
  sendEmailVerification,
  sendPasswordResetEmail,
  signInWithEmailAndPassword,
  signInWithPhoneNumber,
  signInWithPopup,
  verifyBeforeUpdateEmail,
  signOut as firebaseSignOut,
  type Auth,
} from "firebase/auth";
import { create } from "zustand";
import { APP_NAME } from "./appName";
import { trackSignup } from "./metaPixel";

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
  | { status: "signed_out"; error?: string }
  /** Signed in; `allowed` once /api/me has said yes (false: no access). */
  | { status: "signed_in"; email: string; allowed: boolean | null };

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

/** Create an account and send its verification link. */
export async function signUpWithEmail(email: string, password: string): Promise<void> {
  const made = await createUserWithEmailAndPassword(auth(), email, password);
  trackSignup(made.user.uid);
  await sendEmailVerification(made.user);
}

export async function signInWithEmail(email: string, password: string): Promise<void> {
  await signInWithEmailAndPassword(auth(), email, password);
}

export async function resetPassword(email: string): Promise<void> {
  await sendPasswordResetEmail(auth(), email);
}

/** The phone number already on the signed-in account ("": none). */
export function linkedPhone(): string {
  return firebaseAuth?.currentUser?.phoneNumber ?? "";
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

/** Add an email to a phone account: it takes effect when its link is clicked. */
export async function addEmail(email: string): Promise<void> {
  const user = auth().currentUser;
  if (user) await verifyBeforeUpdateEmail(user, email);
}

/** Text a code to `phone`; the returned function checks it. `link` adds the
    number to the signed-in account instead of signing in with it. `button`
    is what Firebase's invisible reCAPTCHA hangs on. */
export async function sendCode(
  phone: string,
  button: HTMLElement,
  link = false,
): Promise<(code: string) => Promise<void>> {
  // Each try needs a fresh holder: a reCAPTCHA can't be drawn twice.
  const holder = document.createElement("div");
  button.after(holder);
  const verifier = new RecaptchaVerifier(auth(), holder, { size: "invisible" });
  try {
    const user = auth().currentUser;
    const sent =
      link && user
        ? await linkWithPhoneNumber(user, phone, verifier)
        : await signInWithPhoneNumber(auth(), phone, verifier);
    return async (code) => {
      const result = await sent.confirm(code);
      // Linking a number to an existing account isn't a signup.
      if (!link && getAdditionalUserInfo(result)?.isNewUser) trackSignup(result.user.uid);
    };
  } finally {
    verifier.clear();
    holder.remove();
  }
}
let devEmail: string | null = null;

export const useAuth = create<AuthStore>()((set, get) => ({
  state: { status: "loading" },
  async signIn(email) {
    if (firebaseAuth) {
      try {
        const result = await signInWithPopup(firebaseAuth, new GoogleAuthProvider());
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

/** Start listening for the remembered sign-in (once, before rendering). */
export function startAuth(): void {
  if (USES_FIREBASE) {
    firebaseAuth = getAuth(initializeApp(firebaseConfig));
    onIdTokenChanged(firebaseAuth, (user) => {
      const current = useAuth.getState().state;
      if (!user) {
        useAuth.setState({ state: { status: "signed_out" } });
        return;
      }
      // A phone account has no email until one is added.
      const who = user.email ?? user.phoneNumber ?? "";
      if (current.status !== "signed_in" || current.email !== who) {
        useAuth.setState({ state: { status: "signed_in", email: who, allowed: null } });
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
