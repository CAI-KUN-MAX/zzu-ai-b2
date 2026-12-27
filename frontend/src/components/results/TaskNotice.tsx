import { useEffect, useState } from "react";
import { AlertCircle, LoaderCircle } from "lucide-react";
import type { JobMatchTask } from "../../types";
import { Button, Skeleton } from "../ui";
import { embeddingError } from "./analysis";

interface TaskNoticeProps {
  task: JobMatchTask | null;
  error: string | null;
  transient: boolean;
  polling: boolean;
  restarting: boolean;
  onRestart: () => void;
  onRefetch: () => void;
}

function ElapsedTime({ start }: { start: number }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const seconds = Math.max(0, Math.floor((now - start) / 1000));
  return (
    <span>
      已等待 {seconds >= 60 ? `${Math.floor(seconds / 60)} 分 ` : ""}{seconds % 60} 秒
    </span>
  );
}

function TaskProgress({ task }: { task: JobMatchTask | null }) {
  const started = Date.parse(task?.analysis_started_at ?? "");
  const total = task?.analysis_total;
  const done = task?.analysis_completed ?? task?.items?.filter(
    item => item.analysis_status === "succeeded" ||
      (item.analysis_status === "degraded" && !["ai_disabled", "not_selected"].includes(item.degraded_reason ?? ""))
  ).length;
  const analyzing = Number.isFinite(started);
  const hasPartial = Boolean(task?.items?.length);
  const title = !task ? "正在获取匹配进度" :
    task.status === "queued" ? "等待匹配" : analyzing ? "正在生成简历诊断" :
      task.embedding_status === "pending" ? "正在比较简历与岗位描述" : "正在计算基础分";

  return (
    <>
      <div className="match-progress">
        <div role="status">
          <LoaderCircle size={18} className="animate-spin" aria-hidden="true" />
          <strong>{title}</strong>
          {analyzing && done != null && total ? <span>已完成 {done} / {total} 个岗位</span> : null}
        </div>
        {analyzing && <ElapsedTime start={started} />}
        {hasPartial && <span>分析完成后排名可能变化</span>}
        {task && Number.isFinite(task.progress) && (
          <progress max={100} value={task.progress} aria-label="任务进度" />
        )}
      </div>
      {!hasPartial && (
        <div className="match-loading" aria-hidden="true">
          <Skeleton /><Skeleton /><Skeleton /><Skeleton />
        </div>
      )}
    </>
  );
}

export function TaskNotice({
  task, error, transient, polling, restarting, onRestart, onRefetch,
}: TaskNoticeProps) {
  if (error || task?.status === "failed") {
    const title = transient ? (polling ? "网络波动，正在自动重试" : "暂时无法获取进度") :
      task?.error_code === "JOB_MATCH_TIMEOUT" ? "整批匹配超时" : "岗位匹配失败";
    return (
      <div className="match-notice match-error" role="alert">
        <AlertCircle size={20} aria-hidden="true" />
        <div>
          <h2>{title}</h2>
          <p>{error || task?.error}</p>
          {transient && <p>任务可能仍在后台进行，无需重新上传简历。</p>}
          {task?.items?.length ? <p>下方保留了已经返回的结果。</p> : null}
        </div>
        <Button size="sm" loading={restarting} onClick={transient ? onRefetch : onRestart}>
          {transient ? "重新获取" : "用同一份简历重新匹配"}
        </Button>
      </div>
    );
  }
  if (task?.status !== "succeeded") return <TaskProgress task={task} />;
  if (task.embedding_status !== "degraded") return null;

  return (
    <div className="match-notice" role="status">
      <AlertCircle size={18} aria-hidden="true" />
      <p>因{embeddingError(task.embedding_error)}，本次未能比较内容相近程度，基础分按规则计算。</p>
    </div>
  );
}
