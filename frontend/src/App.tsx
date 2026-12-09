import { lazy, Suspense } from "react";
import { OutOfCredits } from "./pages/OutOfCredits";
import { SignInGate } from "./pages/SignIn";

// The signed-in app (canvas, editor, dashboard) is most of the code, and
// visitors on the landing page never need it: it loads once they are in.
const SignedInApp = lazy(() => import("./SignedInApp"));

export function App() {
  return (
    <SignInGate>
      <Suspense fallback={null}>
        <SignedInApp />
      </Suspense>
      <OutOfCredits />
    </SignInGate>
  );
}
