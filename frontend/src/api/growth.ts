import { API_BASE, request, toApiError } from "./http";

export type DimensionName = "professional_knowledge" | "logical_thinking" | "communication" | "project_practice" | "problem_solving" | "job_fit";
export interface Dimension { score: number | null; reason: string; evidence: { round: number; quote: string }[] }
export interface DeepReport {
  version: string; generated_at: string; job_direction: string | null; overall_score: number | null;
  summary: string; strengths: string[]; weaknesses: string[]; priorities: string[]; advice: string[];
  dimensions: Record<DimensionName, Dimension>;
  rounds: { round: number; question: string; answer: string; analysis: string; example: string; rationale: string }[];
}
export interface ReportState { interview_id: string; status: "not_started" | "running" | "queued" | "succeeded" | "failed"; report: DeepReport | null; error: string | null }
export interface Overview { interview_count: number; reports: { interview_id: string; created_at: string; title: string; report: DeepReport }[]; goal: string; achievements: string[]; latest_score: number | null; latest_change: number | null; latest_interview_id?: string | null }
export interface Practice { id: string; interview_id: string; dimension: DimensionName; question: string; answer: string | null; feedback: { feedback: string; improvements: string[] } | null; created_at: string }

const base = (id: string) => `/api/interviews/${encodeURIComponent(id)}`;
const post = <T>(path: string, body?: unknown, timeout?: number) => request<T>(path, { method: "POST", timeout, ...(body === undefined ? {} : { body: JSON.stringify(body), headers: { "Content-Type": "application/json" } }) });
export const getOverview = (signal?: AbortSignal) => request<Overview>("/api/growth", { signal });
export const getReport = (id: string, signal?: AbortSignal) => request<ReportState>(`${base(id)}/deep-report`, { signal });
export const generateReport = (id: string) => post<ReportState>(`${base(id)}/deep-report`);
export const setDirection = (id: string, direction: string | null) => post(`${base(id)}/job-direction`, { direction });
export const setGoal = (goal: string) => post("/api/growth/goal", { goal });
export const compareReports = (first: string, second: string) => request<{ first: DeepReport; second: DeepReport; comparable: boolean; overall_change: number | null }>(`/api/growth/compare?${new URLSearchParams({ first, second })}`);
export const listPractices = (signal?: AbortSignal) => request<{ items: Practice[] }>("/api/growth/practices", { signal });
export const createPractice = (interview_id: string, dimension: DimensionName) => post<Practice>("/api/growth/practices", { interview_id, dimension }, 115000);
export const answerPractice = (id: string, answer: string) => post<Practice>(`/api/growth/practices/${encodeURIComponent(id)}/answer`, { answer }, 115000);
export async function downloadReport(id: string) {
  const response = await fetch(`${API_BASE}${base(id)}/deep-report.pdf`, { credentials: "include" });
  if (!response.ok) throw toApiError(await response.json().catch(() => null), response.status);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a"); link.href = url; link.download = "interview-report.pdf"; link.click();
  URL.revokeObjectURL(url);
}
