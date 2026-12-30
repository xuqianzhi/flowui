// The models the demo's pickers offer: a signed-out visitor can't ask the API
// (GET /api/models/v2 needs a sign-in). Copied from the backend's catalog
// (backend/src/canvas_api/catalog.py): keep them in step.
import type { ModelInfo } from "../api/types";

const standard = { requires_quote: false, credits_per_input_image: 0, resolution_by_quality: null, aspect_ratio_by_size: null };
const seedream = { ...standard, requires_quote: true, aspect_ratio_by_size: { "1024x1024": "1:1", "1536x1024": "3:2", "1024x1536": "2:3" } };

export const DEMO_MODELS: ModelInfo[] = [
  { ...standard, id: "gpt-6-luna", kind: "text", label: "GPT-6 Luna", default: true, free: true, credits: 1, credits_by_quality: {}, credits_by_second: {}, max_images: 10, max_videos: 0, ratios: null, durations: null, white_model: false, video_input_rate: 0 },
  { ...standard, id: "gpt-6.1-terra", kind: "text", label: "GPT-6.1 Terra", default: false, free: false, credits: 1, credits_by_quality: {}, credits_by_second: {}, max_images: 10, max_videos: 0, ratios: null, durations: null, white_model: false, video_input_rate: 0 },
  { ...standard, id: "flux-2-klein", kind: "image", label: "FLUX.2 Klein 4B", default: true, free: true, credits: 2, credits_by_quality: {}, credits_by_second: {}, max_images: 4, max_videos: 0, ratios: null, durations: null, white_model: false, video_input_rate: 0 },
  { ...standard, id: "seedream-4.5", kind: "image", label: "Seedream 4.5", default: false, free: false, credits: 5, credits_by_quality: {}, credits_by_second: {}, max_images: 10, max_videos: 0, ratios: null, durations: null, white_model: false, video_input_rate: 0 },
  { ...seedream, id: "seedream-5.0-lite", kind: "image", label: "Seedream 5.0 Lite", default: false, free: false, credits: 5, credits_by_quality: {}, credits_by_second: {}, max_images: 10, max_videos: 0, ratios: null, durations: null, white_model: false, video_input_rate: 0 },
  { ...seedream, id: "seedream-5.5", kind: "image", label: "Seedream 5.5", default: false, free: false, credits: 0, credits_by_quality: {"low": 3, "medium": 5, "high": 10}, credits_per_input_image: 1, resolution_by_quality: {"low": "1K", "medium": "1.5K", "high": "2K"}, credits_by_second: {}, max_images: 10, max_videos: 0, ratios: null, durations: null, white_model: false, video_input_rate: 0 },
  { ...standard, id: "gpt-image-2.6-sunburst", kind: "image", label: "GPT Image 2.6 Sunburst", default: false, free: false, credits: 0, credits_by_quality: {"low": 8, "medium": 5, "high": 15}, credits_by_second: {}, max_images: 10, max_videos: 0, ratios: null, durations: null, white_model: false, video_input_rate: 0 },
  { ...standard, id: "gpt-image-2.6-flare", kind: "image", label: "GPT Image 2.6 Flare", default: false, free: false, credits: 0, credits_by_quality: {"low": 8, "medium": 5, "high": 15}, credits_by_second: {}, max_images: 10, max_videos: 0, ratios: null, durations: null, white_model: false, video_input_rate: 0 },
  { ...standard, id: "nano-banana-pro", kind: "image", label: "Nano Banana Pro", default: false, free: false, credits: 18, credits_by_quality: {}, credits_by_second: {}, max_images: 10, max_videos: 0, ratios: null, durations: null, white_model: false, video_input_rate: 0 },
  { ...standard, id: "wan-3.0", kind: "video", label: "Wan 3.0", default: false, free: false, credits: 0, credits_by_quality: {}, credits_by_second: {"480p": 6, "720p": 12, "1080p": 25}, max_images: 9, max_videos: 3, ratios: ["16:9", "4:3", "1:1", "3:4", "9:16"], durations: null, white_model: false, video_input_rate: 1 },
  { ...standard, id: "seedance-2.0", kind: "video", label: "Seedance 2.0", default: true, free: false, credits: 0, credits_by_quality: {}, credits_by_second: {"480p": 12, "720p": 26, "1080p": 64}, max_images: 9, max_videos: 3, ratios: null, durations: null, white_model: false, video_input_rate: 0.6 },
  { ...standard, id: "seedance-2.5", kind: "video", label: "Seedance 2.5", default: false, free: false, credits: 0, credits_by_quality: {}, credits_by_second: {"480p": 18, "720p": 40, "1080p": 98}, max_images: 9, max_videos: 3, ratios: null, durations: null, white_model: true, video_input_rate: 0.6 },
  { ...standard, id: "veo-3.1", kind: "video", label: "Veo 3.1", default: false, free: false, credits: 0, credits_by_quality: {}, credits_by_second: {"720p": 49, "1080p": 49}, max_images: 3, max_videos: 0, ratios: ["16:9", "9:16"], durations: [4, 6, 8], white_model: false, video_input_rate: 0 },
];
