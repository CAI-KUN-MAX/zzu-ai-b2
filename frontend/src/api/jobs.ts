import type {
  DiagnoseResponse,
  Job,
  JobList,
  JobMatchItem,
  JobMatchTask,
  MatchContext,
} from "../types";
import jobsMock from "../mock/jobs.json";
import { mockTasks } from "../lib/mockTasks";
import { IS_MOCK_MODE, request, wait, toApiError } from "./http";

interface MockScore {
  stage1: number;
  final: number;
  level: "high" | "medium" | "low";
  level_label: string;
  matched: string[];
  missing: string[];
  reason: string;
}

const MOCK_JOBS = jobsMock.jobs as Job[];
const MOCK_SCORES = jobsMock.scores as Record<string, MockScore>;
const MOCK_REPORTS = jobsMock.reports as Record<string, DiagnoseResponse>;
const MOCK_VERSION = jobsMock.catalogue_version as string;

const mockMatches = mockTasks<{ ids: string[]; resumeId: string; polls: number }>("matches");

export interface ListJobsParams {
  category?: string;
  education?: string;
  page?: number;
  page_size?: number;
}

/** GET /api/jobs —— 岗位目录（分页 + 类别/学历筛选） */
export async function listJobs(
  params: ListJobsParams = {},
  signal?: AbortSignal
): Promise<JobList> {
  const page = params.page ?? 1;
  const pageSize = params.page_size ?? 20;

  if (IS_MOCK_MODE) {
    await wait(400);
    const filtered = MOCK_JOBS.filter(
      (job) =>
        (!params.category || job.category === params.category) &&
        (!params.education || job.education === params.education)
    );
    const start = (page - 1) * pageSize;
    return {
      catalogue_version: MOCK_VERSION,
      total: filtered.length,
      page,
      page_size: pageSize,
      items: filtered.slice(start, start + pageSize),
    };
  }

  const query = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  if (params.category) query.set("category", params.category);
  if (params.education) query.set("education", params.education);

  return request<JobList>(`/api/jobs?${query.toString()}`, { signal });
}

function buildMockItem(jobId: string, withReport: boolean): JobMatchItem {
  const score = MOCK_SCORES[jobId];
  const job = MOCK_JOBS.find((item) => item.job_id === jobId);
  const mockReport = withReport ? MOCK_REPORTS[jobId] ?? null : null;
  const report = mockReport ? { ...mockReport, meta: { ...mockReport.meta, mode: "mock" } } : null;

  return {
    job_id: jobId,
    title: job?.title ?? "未知岗位",
    score: score?.final ?? 60,
    stage1_score: score?.stage1 ?? 60,
    rule_score: score?.stage1 ?? 60,
    embedding_similarity: 0.78,
    level: score?.level ?? "medium",
    level_label: score?.level_label ?? "较匹配",
    subscores: [
      { key: "skill_match", label: "技能关键词", score: Math.round((score?.stage1 ?? 60) * 0.95), weight: 0.55 },
      { key: "text_similarity", label: "文本相似度", score: Math.round((score?.stage1 ?? 60) * 0.9), weight: 0.3 },
      { key: "education_match", label: "学历匹配", score: 90, weight: 0.15 },
    ],
    matched: score?.matched ?? [],
    missing: score?.missing ?? [],
    reason: score?.reason ?? null,
    degraded: true,
    degraded_reason: report ? "mock_report" : "not_selected",
    analysis_status: "degraded",
    report,
  };
}

function mockStep(taskId: string): JobMatchTask {
  const record = mockMatches.get(taskId);
  if (!record || !Array.isArray(record.ids)) throw toApiError({ detail: "演示任务已失效，请重新匹配。" }, 404);
  const jobIds = record.ids;
  const times = record.polls + 1;
  if (times <= 3) mockMatches.set(taskId, { ...record, polls: times });

  const total = jobIds.length;
  if (times === 1) {
    return {
      status: "running",
      stage: `基础评分 ${Math.min(2, total)}/${total}`,
      progress: 35,
      analysis_completed: 0,
      analysis_total: Math.min(2, total),
      analysis_started_at: null,
      embedding_status: "succeeded",
      embedding_error: null,
      error: null,
      error_code: null,
      items: jobIds.slice(0, 2).map((id) => buildMockItem(id, false)),
    };
  }
  if (times === 2) {
    return {
      status: "running",
      stage: `生成推荐理由 ${Math.min(3, total)}/${total}`,
      progress: 78,
      analysis_completed: 1,
      analysis_total: Math.min(2, total),
      analysis_started_at: new Date(Date.now() - 8000).toISOString(),
      embedding_status: "succeeded",
      embedding_error: null,
      error: null,
      error_code: null,
      items: jobIds.slice(0, 3).map((id, index) => buildMockItem(id, index < 2)),
    };
  }

  return {
    status: "succeeded",
    stage: `匹配完成 ${total}/${total}`,
    progress: 100,
    analysis_completed: Math.min(2, total),
    analysis_total: Math.min(2, total),
    analysis_started_at: new Date(Date.now() - 20000).toISOString(),
    embedding_status: "succeeded",
    embedding_error: null,
    error: null,
    error_code: null,
    // 前两个岗位给完整报告，其余降级，用来演示两种展示形态
    items: jobIds
      .map((id, index) => buildMockItem(id, index < 2))
      .sort((a, b) => b.score - a.score),
  };
}

/** POST /api/job-matches —— 只传 job_ids，JD 由后端按目录补全 */
export async function createJobMatch(
  resumeId: string,
  jobIds: string[]
): Promise<{ task_id: string }> {
  if (IS_MOCK_MODE) {
    await wait(900);
    const taskId = `mock-job-${Date.now()}`;
    const ids = jobIds;
    mockMatches.set(taskId, { ids, resumeId, polls: 0 });
    return { task_id: taskId };
  }

  return request<{ task_id: string }>("/api/job-matches", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ resume_id: resumeId, job_ids: jobIds }),
    timeoutMessage: "创建岗位匹配任务超时，请稍后重试",
  });
}

export async function createJobRecommendation(resumeId: string, intent?: { category?: string; city?: string }): Promise<{ task_id: string }> {
  if (IS_MOCK_MODE) {
    await wait(600);
    const taskId = `mock-rec-${Date.now()}`;
    const ids = MOCK_JOBS.filter((job) => (!intent?.category || job.category === intent.category) && (!intent?.city || job.cities.includes(intent.city))).slice(0, 8).map((job) => job.job_id);
    mockMatches.set(taskId, { ids, resumeId, polls: 0 });
    return { task_id: taskId };
  }
  return request<{ task_id: string }>("/api/job-recommendations", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ resume_id: resumeId, ...intent }),
    timeoutMessage: "创建推荐任务超时，请稍后重试",
  });
}

export async function getJob(jobId: string): Promise<Job> {
  if (IS_MOCK_MODE) {
    const job = MOCK_JOBS.find((item) => item.job_id === jobId);
    if (!job) throw new Error("岗位不存在");
    return job;
  }
  return request<Job>(`/api/jobs/${encodeURIComponent(jobId)}`);
}

export async function retryJobAnalysis(
  taskId: string,
  jobId: string,
  options?: { useCache?: boolean }
): Promise<{ task_id: string }> {
  if (IS_MOCK_MODE) return createJobMatch(mockMatches.get(taskId)?.resumeId ?? "mock-resume", [jobId]);
  const query = options?.useCache ? "?use_cache=true" : "";
  return request<{ task_id: string }>(
    `/api/job-matches/${encodeURIComponent(taskId)}/items/${encodeURIComponent(jobId)}/retry${query}`,
    { method: "POST", timeoutMessage: "重新分析请求超时，请稍后重试" }
  );
}

/** GET /api/job-matches/{task_id} */
export async function getJobMatchTask(
  taskId: string,
  signal?: AbortSignal
): Promise<JobMatchTask> {
  if (IS_MOCK_MODE) {
    await wait(400);
    signal?.throwIfAborted();
    return mockStep(taskId);
  }
  return request<JobMatchTask>(`/api/job-matches/${encodeURIComponent(taskId)}`, { signal });
}

/** GET /api/job-matches/{task_id}/items/{job_id}/context —— 诊断与面试的上下文 */
export async function getMatchContext(
  taskId: string,
  jobId: string,
  signal?: AbortSignal
): Promise<MatchContext> {
  if (IS_MOCK_MODE) {
    await wait(300);
    const job = MOCK_JOBS.find((item) => item.job_id === jobId);
    const record = mockMatches.get(taskId);
    if (!record?.ids.includes(jobId)) throw toApiError({ detail: "该演示岗位上下文已失效。" }, 404);
    const { resumeId } = record;
    return {
      resume_id: resumeId,
      job_id: jobId,
      diagnose_request: { resume_text: "（mock 简历文本）", jd_text: job?.jd_text ?? "" },
      interview_request: { resume_id: resumeId, jd_text: job?.jd_text ?? "" },
    };
  }

  return request<MatchContext>(
    `/api/job-matches/${encodeURIComponent(taskId)}/items/${encodeURIComponent(jobId)}/context`,
    { signal }
  );
}
