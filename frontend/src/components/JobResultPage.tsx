import { useEffect, useMemo, useRef, useState } from "react";
import { FileText, ListRestart } from "lucide-react";
import type { Job, JobMatchItem, ResumeStatus } from "../types";
import { retryJobAnalysis, createJobMatch, createJobRecommendation, getJob, getJobMatchTask, getMatchContext } from "../api/jobs";
import { readInterviewTips, saveInterviewTips } from "../lib/interviewTips";
import { useTask } from "../lib/useTask";
import { useLayerBack } from "../lib/useLayerBack";
import { InterviewPage } from "./InterviewPage";
import { Button, EmptyState } from "./ui";
import { MatchDetail, type InterviewTarget } from "./results/MatchDetail";
import { Ranking } from "./results/Ranking";
import { TaskNotice } from "./results/TaskNotice";
import "../styles/results.css";

interface JobResultPageProps {
  taskId: string;
  resumeId: string;
  resumeName: string;
  resumeStatus: ResumeStatus;
  jobIndex: Record<string, Job>;
  jobIds: string[];
  onOpenGrowth: (id: string) => void;
  onReset: () => void;
  mode?: "recommend" | "manual";
  onRestart: (taskId: string) => void;
  interviewOpen: boolean;
  onInterviewOpenChange: (open: boolean) => void;
}

// 自动推荐只返回岗位 ID，列表排序变化时复用这次任务里已请求的目录数据。
function useResultJobs(items: JobMatchItem[], jobIndex: Record<string, Job>) {
  const [loaded, setLoaded] = useState<Record<string, Job>>({});
  const requested = useRef(new Map<string, Promise<Job>>());
  useEffect(() => {
    let active = true;
    for (const { job_id: id } of items) {
      if (jobIndex[id] || loaded[id]) continue;
      const request = requested.current.get(id) ?? getJob(id);
      requested.current.set(id, request);
      request.then(job => {
        if (active && job.job_id === id) setLoaded(previous => ({ ...previous, [id]: job }));
      }).catch(() => {
        // 允许后续轮询时重试；仍可凭任务中的岗位快照查看报告及面试。
        requested.current.delete(id);
      });
    }
    return () => { active = false; };
  }, [items, jobIndex, loaded]);
  return { ...loaded, ...jobIndex };
}

export function JobResultPage({
  taskId, resumeId, resumeName, resumeStatus, jobIndex, jobIds,
  onOpenGrowth, onReset, onRestart, mode, interviewOpen, onInterviewOpenChange,
}: JobResultPageProps) {
  const { data: task, error, transient, polling, retry } = useTask(getJobMatchTask, taskId);
  const [overrides, setOverrides] = useState<Record<string, JobMatchItem>>({});
  const [retryTaskIds, setRetryTaskIds] = useState<Record<string, string>>({});
  const [itemRetry, setItemRetry] = useState<{ jobId: string; taskId: string | null; startedAt: string } | null>(null);
  const [itemRetryError, setItemRetryError] = useState<string | null>(null);
  const retryInFlight = useRef(false);
  const currentTaskId = useRef(taskId);
  currentTaskId.current = taskId;
  const { data: retryTask, error: retryPollError, polling: retryPolling, transient: retryTransient, retry: refetchRetry } = useTask(getJobMatchTask, itemRetry?.taskId ?? null);
  useEffect(() => {
    if (itemRetry?.taskId && retryPollError && !retryPolling && !retryTransient) {
      setOverrides(previous => {
        const next = { ...previous };
        delete next[itemRetry.jobId];
        return next;
      });
      setRetryTaskIds(previous => {
        const next = { ...previous };
        delete next[itemRetry.jobId];
        return next;
      });
      setItemRetryError(retryPollError);
      setItemRetry(null);
      retryInFlight.current = false;
    }
  }, [itemRetry?.taskId, retryPollError, retryPolling, retryTransient]);
  useEffect(() => {
    setOverrides({}); setRetryTaskIds({}); setItemRetry(null); setItemRetryError(null); retryInFlight.current = false;
  }, [taskId]);
  useEffect(() => {
    if (!retryTask || !itemRetry?.taskId) return;
    const item = retryTask.items.find(i => i.job_id === itemRetry.jobId);
    if (item && retryTask.status === "succeeded") {
      setOverrides(previous => ({ ...previous, [item.job_id]: item }));
      setRetryTaskIds(previous => ({ ...previous, [item.job_id]: itemRetry.taskId! }));
    }
    if (retryTask.status === "succeeded" || retryTask.status === "failed") {
      retryInFlight.current = false;
      if (retryTask.status === "failed") setItemRetryError(retryTask.error ?? "重新分析未完成，请重试");
      setItemRetry(null);
    }
  }, [retryTask, itemRetry?.taskId]);
  const autoTriggered = useRef<Set<string>>(new Set());
  useEffect(() => {
    autoTriggered.current.clear();
  }, [taskId]);

  async function handleItemRetry(jobId: string, options?: { useCache?: boolean }) {
    if (retryInFlight.current) return;
    setSelectedId(jobId);
    retryInFlight.current = true;
    setItemRetryError(null);
    const parentId = taskId;
    setItemRetry({ jobId, taskId: null, startedAt: new Date().toISOString() });
    try {
      const created = await retryJobAnalysis(parentId, jobId, options);
      if (currentTaskId.current === parentId) setItemRetry(previous => previous ? { ...previous, taskId: created.task_id } : null);
    } catch (error) {
      if (currentTaskId.current === parentId) {
        setItemRetryError(error instanceof Error ? error.message : "重新分析未能发起");
        setItemRetry(null); retryInFlight.current = false;
      }
    }
  }
  const [restarting, setRestarting] = useState(false);
  const [restartError, setRestartError] = useState<string>();
  const restartInFlight = useRef(false);
  const [selectedId, setSelectedId] = useState<string>();
  const [tab, setTab] = useState(0);
  const [interview, setInterview] = useState<InterviewTarget>();
  const [tips, setTips] = useState(() => readInterviewTips(taskId, resumeId));
  const resultScrollY = useRef(0);
  const layout = useRef<HTMLDivElement>(null);
  const interviewing = interviewOpen && !!interview;

  useLayerBack(tab !== 0, () => setTab(0));
  useLayerBack(interviewing, () => onInterviewOpenChange(false));

  const items = useMemo(() => {
    const ordered = (task?.items ?? []).map(item => overrides[item.job_id] ?? item);
    if (task?.status === "succeeded") ordered.sort((a, b) => b.score - a.score);
    return mode === "recommend" ? ordered.slice(0, 20) : ordered;
  }, [task, mode, overrides]);
  const selected = items.find(item => item.job_id === selectedId) ?? items[0];
  const jobs = useResultJobs(items, jobIndex);
  const failedCount = items.filter(item => ["model_failed", "item_timeout", "batch_timeout"]
    .includes(item.degraded_reason ?? "")).length;

  useEffect(() => {
    if (interviewing || !interview) return;
    const frame = requestAnimationFrame(() => {
      window.scrollTo({ top: resultScrollY.current, behavior: "instant" });
      layout.current?.querySelector<HTMLButtonElement>(".match-practice")?.focus({ preventScroll: true });
    });
    return () => cancelAnimationFrame(frame);
  }, [interview, interviewing]);

  function choose(id: string) {
    setSelectedId(id);
    // Viewing a recommendation must not rewrite ranking or create a history row.
    const top = layout.current?.getBoundingClientRect().top;
    if (top !== undefined && top < 0) layout.current?.scrollIntoView({ block: "start" });
  }

  function startInterview(target: InterviewTarget) {
    resultScrollY.current = window.scrollY;
    setSelectedId(target.jobId);
    setInterview(target);
    try { sessionStorage.setItem("offer.activeInterviewJob", target.jobId); } catch { /* optional */ }
    onInterviewOpenChange(true);
  }

  useEffect(() => {
    if (!interviewOpen || interview || !selected) return;
    let cancelled = false;
    const jobId = (() => {
      try { return sessionStorage.getItem("offer.activeInterviewJob") || selected.job_id; } catch { return selected.job_id; }
    })();
    const item = items.find(row => row.job_id === jobId) ?? selected;
    getMatchContext(taskId, item.job_id).then((context) => {
      if (!cancelled) setInterview({ request: context.interview_request, title: item.title, jobId: item.job_id });
    }).catch(() => {
      if (!cancelled) onInterviewOpenChange(false);
    });
    return () => { cancelled = true; };
  }, [interviewOpen, interview, selected, items, taskId, onInterviewOpenChange]);

  function exitInterview(confirmed?: string[]) {
    if (confirmed && interview) {
      const next = { ...tips, [interview.jobId]: confirmed };
      setTips(next);
      saveInterviewTips(taskId, resumeId, next);
    }
    onInterviewOpenChange(false);
  }

  async function restart() {
    if (restartInFlight.current) return;
    const ids = jobIds.length ? jobIds : items.map(item => item.job_id);
    if (ids.length === 0 && mode !== "recommend") return onReset();
    restartInFlight.current = true;
    setRestarting(true);
    setRestartError(undefined);
    try {
      const { task_id } = mode === "recommend"
        ? await createJobRecommendation(resumeId)
        : await createJobMatch(resumeId, ids);
      onRestart(task_id);
    } catch (err) {
      setRestartError(err instanceof Error ? err.message : "重新匹配失败，请稍后再试。");
    } finally {
      restartInFlight.current = false;
      setRestarting(false);
    }
  }

  return (
    <>
      {interviewing && (
        <InterviewPage
          resumeId={interview.request.resume_id}
          resumeName={resumeName}
          resumeStatus={resumeStatus}
          jdText={interview.request.jd_text}
          jobTitle={jobs[interview.jobId] ? `${jobs[interview.jobId].title} · ${jobs[interview.jobId].company}` : interview.title}
          confirmedTips={tips[interview.jobId]}
          onOpenGrowth={onOpenGrowth} onExit={exitInterview}
        />
      )}
      <div className="container-page match-results" hidden={interviewing}>
        <header className="page-heading match-heading">
          <div>
            <h1 className="page-title">{mode === "recommend" ? "为你推荐" : "匹配结果"}</h1>
            <p className="page-subtitle">
              <FileText size={16} aria-hidden="true" />
              <span title={resumeName}>{resumeName}</span>
              {items.length > 0 && <span>· {items.length} 个岗位</span>}
            </p>
          </div>
          <Button variant="secondary" onClick={onReset}>
            <ListRestart size={18} aria-hidden="true" />重新选岗
          </Button>
        </header>
        <TaskNotice
          task={task} error={error} transient={transient} polling={polling}
          restarting={restarting} onRestart={restart} onRefetch={retry}
        />
        {itemRetryError && <p role="alert">{itemRetryError}</p>}
        {itemRetry && <p role="status">正在重新分析岗位…</p>}
        {retryTransient && retryPollError && <Button onClick={refetchRetry}>重新获取分析进度</Button>}
        {task?.status === "succeeded" && failedCount > 0 && (
          <p role="status" className="match-notice">部分完成，{failedCount} 个岗位未能生成深度诊断。选中对应岗位可重新诊断。</p>
        )}
        {selected && (task?.status === "succeeded" || task?.status === "failed") && selected.degraded && selected.degraded_reason !== "not_selected" && (
          <Button variant="secondary" disabled={!!itemRetry} onClick={() => handleItemRetry(selected.job_id)}>
            重新诊断 · {selected.title}
          </Button>
        )}
        {selected && selected.degraded_reason === "not_selected" && !selected.report && (
          <Button variant="secondary" disabled={!!itemRetry} onClick={() => handleItemRetry(selected.job_id, { useCache: true })}>
            开始深度诊断 · {selected.title}
          </Button>
        )}
        {restartError && <p role="alert" className="match-error">{restartError}</p>}
        {!selected && task?.status === "succeeded" && (
          <EmptyState title="暂时没有匹配的岗位" description="可以从岗位目录中手动选择感兴趣的岗位。">
            <Button onClick={onReset}>手动选择岗位</Button>
          </EmptyState>
        )}
        {selected && (
          <div className="match-layout" ref={layout}>
            <Ranking items={items} jobs={jobs} selected={selected} onChoose={choose} />
            <MatchDetail
              key={selected.job_id}
              item={selected} job={jobs[selected.job_id]}
              taskId={retryTaskIds[selected.job_id] ?? taskId} resumeId={resumeId}
              embedding={task?.embedding_status}
              tab={tab} onTabChange={next => { setSelectedId(selected.job_id); setTab(next); }}
              tips={tips[selected.job_id]}
              onStartInterview={startInterview}
            />
          </div>
        )}
      </div>
    </>
  );
}
