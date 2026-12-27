import { trackingEnabled } from "../analytics/consent";
import { protectPrivateRoutes } from "./index";

protectPrivateRoutes();
if (trackingEnabled) void import("./guideConsent");
