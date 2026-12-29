import { useEffect, useId, useState, type KeyboardEvent } from "react";
import { ArrowUpRight, ChevronDown, MessagesSquare } from "lucide-react";
import { IS_MOCK_MODE } from "../../api/http";
import { getMatchContext } from "../../api/jobs";
import type { EmbeddingStatus, Job, JobMatchItem, MatchContext } from "../../types";
import { JobFacts } from "../JobJdDialog";
import { Button, ProgressRing } from "../ui";
import { Analysis } from "./Analysis";
import { Diagnosis } from "./Diagnosis";
import { analysisLabel, scoreCaption } from "./analysis";

const TABS = ["匹配分析", "岗位详情", "简历诊断"];

export interface InterviewTarget {
  request: MatchContext["interview_request"];
  title: string;
  jobId: string;
}

interface DetailProps {
  item: JobMatchItem;
  job?: Job;
  taskId: string;
  resumeId: string;
  embedding?: EmbeddingStatus;
  tab: number;
  onTabChange: (tab: number) => void;
  tips?: string[];
  onStartInterview: (interview: InterviewTarget) => void;
}

/** 面试必须使用本次任务的岗位快照及原始简历，不能用岗位目录替代。 */
function useInterviewContext(taskId: string, jobId: string, resumeId: string) {
  const [request, setRequest] = useState<InterviewTarget["request"]>();
  const [error, setError] = useState<string>();
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setError(undefined);
    setRequest(undefined);
    getMatchContext(taskId, jobId, signal).then(ctx => {
      if (signal.aborted) return;
      if (
        ctx.job_id !== jobId || ctx.resume_id !== resumeId ||
        ctx.interview_request?.resume_id !== resumeId || !ctx.interview_request.jd_text?.trim()
      ) {
        setError("岗位或简历与本次匹配不一致，请重新匹配。");
        return;
      }
      setRequest(ctx.interview_request);
    }).catch((err: unknown) => {
      if (!signal.aborted) setError(err instanceof Error ? err.message : "暂时无法获取面试所需的岗位信息。");
    });
    return () => controller.abort();
  }, [taskId, jobId, resumeId, attempt]);

  return { request, error, retry: () => setAttempt(n => n + 1) };
}

function Listing({ job }: { job?: Job }) {
  if (!job) return <p className="report-note">暂时无法显示岗位详情，请返回岗位目录核对来源。</p>;
  const canApply = !IS_MOCK_MODE && job.application_status === "open"
    && job.application_url && /^https?:\/\//i.test(job.application_url);
  return (
    <>
      <JobFacts job={job} />
      {canApply ? (
        <a className="match-apply" href={job.application_url!} target="_blank" rel="noopener noreferrer">
          前往投递 <ArrowUpRight size={16} aria-hidden="true" />
        </a>
      ) : !IS_MOCK_MODE && job.application_status === "open" ? (
        <p className="report-note">目录暂未提供单独的投递入口。</p>
      ) : null}
    </>
  );
}

export function MatchDetail({
  item, job, taskId, resumeId, embedding, tab, onTabChange, tips, onStartInterview,
}: DetailProps) {
  const { request, error, retry } = useInterviewContext(taskId, item.job_id, resumeId);
  const id = useId();

  function switchTab(event: KeyboardEvent<HTMLButtonElement>) {
    const next: Record<string, number> = {
      ArrowRight: (tab + 1) % TABS.length,
      ArrowLeft: (tab - 1 + TABS.length) % TABS.length,
      Home: 0, End: TABS.length - 1,
    };
    const index = next[event.key];
    if (index == null) return;
    event.preventDefault();
    onTabChange(index);
    document.getElementById(`${id}-tab-${index}`)?.focus();
  }

  return (
    <article className="match-detail surface fade-in" aria-label="当前岗位" data-level={item.level}>
      <header className="match-hero">
        <div className="match-ring">
          <ProgressRing size={136} value={item.score} color="var(--match-color)" label="匹配分">
            <strong>{item.score}</strong>
            <span>{scoreCaption(item)}</span>
          </ProgressRing>
        </div>
        <div className="match-identity">
          <div className="match-level">
            <span>{item.level_label}</span>{analysisLabel(item)}
            {job && job.application_status !== "open" && (
              <em>{job.application_status === "closed" ? "已关闭" : "待核验"}</em>
            )}
          </div>
          <h2 aria-live="polite">{item.title}</h2>
          {job && <p>{[job.company, job.cities?.join(" / "), job.education].filter(Boolean).join(" · ")}</p>}
        </div>
        <Button
          className="match-practice"
          disabled={!request}
          loading={!request && !error}
          onClick={() => request && onStartInterview({
            request,
            jobId: item.job_id,
            title: job ? `${job.title} · ${job.company}` : item.title,
          })}
        >
          {(request || error) && <MessagesSquare size={17} aria-hidden="true" />}
          开始模拟面试
        </Button>
      </header>
      {error && (
        <div role="alert" className="match-context-error">
          <p className="match-error">{error}</p>
          <Button variant="link" size="sm" onClick={retry}>重新获取</Button>
        </div>
      )}
      {tips?.length ? (
        <details open className="report-fold match-tips">
          <summary>面试后的简历核对提示<ChevronDown size={18} aria-hidden="true" /></summary>
          <p className="report-note">已确认与本岗位和真实经历相符。提示保存在此标签页，关闭后清除。</p>
          <ul>{tips.map((tip, index) => <li key={index}>{tip}</li>)}</ul>
        </details>
      ) : null}
      <div role="tablist" aria-label="岗位报告" className="match-tabs">
        {TABS.map((label, index) => (
          <button
            type="button" role="tab" id={`${id}-tab-${index}`} key={label}
            aria-selected={tab === index} tabIndex={tab === index ? 0 : -1}
            aria-controls={`${id}-panel`}
            onClick={() => onTabChange(index)}
            onKeyDown={switchTab}
          >
            {label}
          </button>
        ))}
      </div>
      <div
        key={tab} className="match-panel fade-in" role="tabpanel" tabIndex={0}
        id={`${id}-panel`} aria-labelledby={`${id}-tab-${tab}`}
      >
        {tab === 0 && <Analysis item={item} embedding={embedding} />}
        {tab === 1 && <Listing job={job} />}
        {tab === 2 && <Diagnosis item={item} />}
      </div>
    </article>
  );
}
