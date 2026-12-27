import { useCallback, useEffect, useMemo, useState } from "react";
import { listJobs } from "../api/jobs";
import type { Job } from "../types";
import { loadDraft, saveDraft } from "./jobMatchStorage";
import { useResumeUpload } from "./useResumeUpload";

export const MAX_JOBS = 50;
export type JobWorkspace = ReturnType<typeof useJobWorkspace>;

/** 接口分页提供完整目录。拿全后再核对草稿，避免误删后续页里选中的岗位。 */
async function loadJobs(signal: AbortSignal) {
  const jobs = new Map<string, Job>();
  let loaded = 0;
  for (let page = 1; ; page++) {
    const result = await listJobs({ page, page_size: 100 }, signal);
    if (!Array.isArray(result.items) || !Number.isFinite(result.total)) {
      throw new Error("岗位目录数据不完整，请重新加载。");
    }
    for (const job of result.items) {
      if (job.application_status !== "closed") jobs.set(job.job_id, job);
    }
    loaded += result.items.length;
    if (loaded >= result.total || signal.aborted) break;
    if (!result.items.length) throw new Error("岗位目录加载中断，请重试。");
  }
  return Array.from(jobs.values());
}

export function useJobWorkspace() {
  const [draft] = useState(loadDraft);
  const upload = useResumeUpload(draft.resumeTaskId);
  const [selected, setSelected] = useState(() => Array.from(new Set(draft.selected)));
  const [jobs, setJobs] = useState<Job[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    saveDraft({ resumeTaskId: upload.taskId, selected });
  }, [upload.taskId, selected]);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setLoading(true);
    setError(null);
    loadJobs(signal).then((allJobs) => {
      if (signal.aborted) return;
      setJobs(allJobs);
      const valid = new Set(allJobs.map((job) => job.job_id));
      setSelected((prev) => prev.filter((id) => valid.has(id)));
    }).catch((err: unknown) => {
      if (!signal.aborted) setError(err instanceof Error ? err.message : "岗位目录加载失败。");
    }).finally(() => {
      if (!signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [attempt]);

  const index = useMemo(() => Object.fromEntries(jobs.map((job) => [job.job_id, job])), [jobs]);
  const toggleJob = useCallback((id: string) => {
    setSelected((prev) => {
      if (prev.includes(id)) return prev.filter((jobId) => jobId !== id);
      return prev.length < MAX_JOBS ? [...prev, id] : prev;
    });
  }, []);

  return {
    jobs, index, loading, error, selected, toggleJob, upload, resume: upload.resume,
    atLimit: selected.length >= MAX_JOBS,
    clearSelection: () => setSelected([]),
    retry: () => setAttempt((value) => value + 1),
  };
}
