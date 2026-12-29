import { useEffect, useRef, useState } from "react";
import { getIngestTask, uploadResumes, validateFiles } from "../api/resumes";
import { loadLastResume, saveLastResume, type StoredResume } from "./jobMatchStorage";
import { useTask } from "./useTask";

export type ResumeUpload = ReturnType<typeof useResumeUpload>;

/** 首页和岗位库共用同一个解析任务。切页保留文件用于重试，刷新时只恢复任务 ID。 */
export function useResumeUpload(initialTask: string | null) {
  const [taskId, setTaskId] = useState(initialTask);
  const [resume, setResume] = useState<StoredResume | null>(() => initialTask ? null : loadLastResume());
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);
  const generation = useRef(0);
  const sending = useRef(false);
  const poll = useTask(getIngestTask, taskId);
  const item = poll.data?.items?.[0];

  // 解析进行中也可能返回部分条目，等任务完成才允许使用这次结果。
  useEffect(() => {
    if (!taskId) return;
    if (poll.fatal) {
      setTaskId(null);
      setUploadError("这份简历已失效，请重新上传。");
      saveLastResume(null);
      return;
    }
    if (poll.data?.status !== "succeeded" || !item) return;
    if (item.status !== "ready" && item.status !== "need_review") return;

    const previous = loadLastResume();
    const saved: StoredResume = {
      resumeId: item.resume_id,
      name: item.name,
      status: item.status,
      savedAt: previous?.resumeId === item.resume_id ? previous.savedAt : Date.now(),
    };
    saveLastResume(saved);
    setResume(saved);
    setFile(null);
  }, [taskId, poll.fatal, poll.data?.status, item]);

  const parseError = poll.data?.status === "succeeded" &&
    (!item || (item.status !== "ready" && item.status !== "need_review"))
    ? item?.error?.message || (item?.status === "not_resume"
      ? "这份文件看起来不像简历，请更换文件。"
      : "无法解析这份简历，请检查文件或更换后重试。")
    : null;
  const error = uploadError || (taskId && (parseError || poll.error));
  const parsing = !!taskId && !resume && !error;
  const busy = uploading || parsing;

  async function accept(files: File[]) {
    if (!files.length || busy || sending.current) return;
    const { errors } = validateFiles(files);
    if (files.length !== 1 || errors.length) {
      setValidationError(files.length > 1 ? "每次只能上传一份简历。" : errors[0]);
      return;
    }

    const attempt = ++generation.current;
    sending.current = true;
    setUploading(true);
    setValidationError(null);
    setUploadError(null);
    // 有效的新文件开始上传后，禁止继续拿旧任务发起匹配。
    setFile(files[0]);
    setResume(null);
    saveLastResume(null);
    setTaskId(null);
    try {
      const { task_id } = await uploadResumes(files);
      if (attempt !== generation.current) return;
      if (!task_id) throw new Error("未收到解析任务，请重新上传。");
      setTaskId(task_id);
    } catch (err) {
      if (attempt !== generation.current) return;
      setUploadError(err instanceof Error ? err.message : "上传失败，请重试。");
    } finally {
      sending.current = false;
      setUploading(false);
    }
  }

  function remove() {
    generation.current++;
    setFile(null);
    setResume(null);
    saveLastResume(null);
    setTaskId(null);
    setUploadError(null);
    setValidationError(null);
  }

  return {
    restore(id: string) {
      if (sending.current || id === taskId) return;
      remove();
      setTaskId(id);
    },
    taskId, file, resume, item, busy, uploading, parsing, accept, remove, validationError,
    error: error || null,
    retry: error && poll.transient ? poll.retry : error && file ? () => void accept([file]) : undefined,
    retryLabel: poll.transient ? "重新获取" : "重试上传",
  };
}
