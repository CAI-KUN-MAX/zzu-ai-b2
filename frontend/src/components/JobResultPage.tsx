import { useEffect, useMemo, useRef, useState } from "react";
import { FileText, ListRestart } from "lucide-react";
import type { Job, JobMatchItem, ResumeStatus } from "../types";
import { createJobMatch, createJobRecommendation, getJob, getJobMatchTask } from "../api/jobs";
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
  onReset, onRestart, mode, interviewOpen, onInterviewOpenChange,
}: JobResultPageProps) {
  const { data: task, error, transient, polling, retry } = useTask(getJobMatchTask, taskId);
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
    const sorted = [...(task?.items ?? [])].sort((a, b) => b.score - a.score);
    return mode === "recommend" ? sorted.slice(0, 8) : sorted;
  }, [task, mode]);
  const selected = items.find(item => item.job_id === selectedId) ?? items[0];
  const jobs = useResultJobs(items, jobIndex);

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
    const top = layout.current?.getBoundingClientRect().top;
    if (top !== undefined && top < 0) layout.current?.scrollIntoView({ block: "start" });
  }

  function startInterview(target: InterviewTarget) {
    resultScrollY.current = window.scrollY;
    setSelectedId(target.jobId);
    setInterview(target);
    onInterviewOpenChange(true);
  }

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
          jobTitle={interview.title}
          confirmedTips={tips[interview.jobId]}
          onExit={exitInterview}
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
              taskId={taskId} resumeId={resumeId}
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
