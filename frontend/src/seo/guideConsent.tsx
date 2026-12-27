import { createRoot } from "react-dom/client";
import { startAnalytics } from "../analytics";
import { startAuth } from "../auth";
import { ConsentBanner } from "../ConsentBanner";

startAuth();
startAnalytics();
createRoot(document.getElementById("root")!).render(<ConsentBanner />);
