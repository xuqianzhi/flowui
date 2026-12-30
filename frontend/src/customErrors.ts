import type { ErrorResponse } from "./api/types";
import type { Language } from "./i18n";

type Detail = ErrorResponse["error"];
type Rule = {
  matches: (message: string, detail?: Detail) => boolean;
  text: Record<Language, string>;
  inputId?: boolean;
};

// First match wins. Add specific rules here, using structured API details when
// available. Saved job and workflow failures only have the provider's text.
const rules: Rule[] = [
  {
    matches: (_, detail) =>
      detail?.code === "workflow_blocked" && detail.context?.reason === "slot_kind",
    text: {
      en: "This step changed type. Remove its old empty nodes and add them again.",
      zh: "步骤类型已更改，请删除原来的空节点后重新添加。",
    },
  },
  {
    matches: (_, detail) =>
      detail?.code === "validation_error" && detail.context?.reason === "refresh_catalog",
    text: {
      en: "Refresh FlowUI to see this model’s price before generating. No credits were charged.",
      zh: "请刷新 FlowUI 查看该模型的价格后再生成。本次未扣除积分。",
    },
  },
  {
    matches: (_, detail) =>
      detail?.code === "validation_error" && detail.context?.reason === "quote_changed",
    text: {
      en: "The model or price changed. Check the updated cost and generate again. No credits were charged.",
      zh: "模型或价格已变更，请确认最新费用后重新生成。本次未扣除积分。",
    },
  },
  {
    matches: (message) =>
      /\bOpenRouter\b/i.test(message) &&
      /\binput image\b.{0,80}?\bmay contain (?:a )?real person\b/i.test(message),
    inputId: true,
    text: {
      en: "OpenRouter flagged a face in the reference image{input} as possibly real. AI images can trigger this too. For Seedance, create a fictional face from text in an image node with Seedream 5.0 Lite or Seedream 5.5. Link the unedited image and retry within 30 days of generation.",
      zh: "OpenRouter 检测到参考图{input}可能包含真人，AI 生成的人脸也可能被误判。使用 Seedance 时，请在图片节点中用 Seedream 5.0 Lite 或 Seedream 5.5 通过文字生成虚构人物，连接未经修改的原图，并在图片生成后 30 天内重试。",
    },
  },
];

/** Translate for display only. Preserve the raw failure on the job for diagnostics. */
export function customErrorMessage(message: string, language: Language, detail?: Detail) {
  const rule = rules.find((entry) => entry.matches(message, detail));
  if (!rule?.inputId) return rule?.text[language];
  // Provider content positions can include text. Keep its exact ID rather than
  // guessing an image number from the current (possibly edited) graph.
  const id = message.match(/\bcontent\[\d+\]/i)?.[0];
  const input = !id ? "" : language === "zh" ? `（${id}）` : ` (${id})`;
  return rule.text[language].replace("{input}", input);
}
