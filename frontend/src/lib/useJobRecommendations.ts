import { useEffect, useState } from "react";
import { createJobRecommendation, getJobMatchTask } from "../api/jobs";
import { getStorageScope } from "./jobMatchStorage";
import { useTask } from "./useTask";

// 严格模式和切页重挂载时复用同一在途请求，每次仅保留当前身份的当前简历。
let pending: { key: string; task: Promise<{ task_id: string }> } | null = null;

export function useJobRecommendations(resumeId?: string) {
  const [task, setTask] = useState<{ key: string; id: string }>();
  const [error, setError] = useState<string>();
  const [attempt, setAttempt] = useState(0);
  const key = JSON.stringify([getStorageScope(), resumeId]);
  const taskId = task?.key === key ? task.id : null;
  const poll = useTask(getJobMatchTask, taskId);

  useEffect(() => {
    setError(undefined);
    setTask(undefined);
    if (!resumeId) return;
    let cancelled = false;
    if (pending?.key !== key) {
      pending = { key, task: createJobRecommendation(resumeId) };
    }
    pending.task.then(({ task_id }) => {
      if (!task_id) throw new Error("未收到推荐任务。");
      if (!cancelled) setTask({ key, id: task_id });
    }).catch((err: unknown) => {
      if (cancelled) return;
      if (pending?.key === key) pending = null;
      setError(err instanceof Error ? err.message : "暂时无法推荐岗位。");
    });
    return () => { cancelled = true; };
  }, [resumeId, attempt, key]);

  function retry() {
    if (poll.transient) {
      poll.retry();
    } else {
      pending = null;
      setAttempt((value) => value + 1);
    }
  }

  return {
    error: error || (taskId && poll.error),
    items: taskId ? poll.data?.items ?? [] : [],
    loading: !!resumeId && !error && !poll.error && (!taskId || poll.data?.status !== "succeeded"),
    retry,
  };
}
