import type { EmbeddingError, JobDegradedReason, JobMatchItem } from "../../types";

const DEGRADED_REASON: Record<JobDegradedReason, string> = {
  ai_disabled: "本次未启用深度诊断。",
  not_selected: "本次仅对部分排名靠前的岗位做深度诊断，未包含这个岗位。",
  input_too_short: "简历或岗位描述过短，无法进行深度诊断。",
  input_too_long: "简历与岗位描述合计超过 2 万字，请精简内容后再试。",
  model_failed: "深度诊断未能完成，请稍后重新匹配。",
  item_timeout: "这个岗位的深度诊断超时。",
  batch_timeout: "整批匹配超时，这个岗位的深度诊断未完成。",
  mock_report: "这份报告是演示数据。",
};

const EMBEDDING_ERROR: Record<EmbeddingError, string> = {
  rate_limited: "服务繁忙",
  timeout: "服务响应超时",
  unavailable: "服务暂时不可用",
  input_too_large: "内容过长",
  authentication_failed: "服务暂时不可用",
  insufficient_balance: "服务暂时不可用",
  invalid_vector: "服务返回异常",
};

export function embeddingError(error?: EmbeddingError | null) {
  return (error && EMBEDDING_ERROR[error]) || "服务暂时不可用";
}

export function similarityLabel(value: number): string {
  const ratio = value > 1 ? value / 100 : value;
  if (ratio >= 0.7) return "很高";
  if (ratio >= 0.55) return "较高";
  if (ratio >= 0.4) return "一般";
  if (ratio >= 0.25) return "较低";
  return "很低";
}

export function isAnalyzing(item: JobMatchItem) {
  return item.analysis_status === "pending" || item.analysis_status === "running";
}

export function scoreCaption(item: Pick<JobMatchItem, "score_kind" | "analysis_status">) {
  if (item.score_kind === "final" || item.analysis_status === "succeeded") return "综合匹配度";
  return "预估分";
}

export function isSample(item: JobMatchItem) {
  return item.degraded_reason === "mock_report" || item.report?.meta?.mode === "mock";
}

export function analysisLabel(item: JobMatchItem) {
  if (isAnalyzing(item)) return "分析中";
  if (isSample(item)) return "模拟报告";
  if (item.report) return "已诊断";
  return "基础评分";
}

export function noReportReason(item: JobMatchItem): string {
  if (isAnalyzing(item)) return "深度诊断完成后，报告将自动显示。";
  const reason = item.degraded_reason && DEGRADED_REASON[item.degraded_reason];
  return reason || "这个岗位暂时没有深度诊断报告。";
}
