import { useEffect, useRef, useState } from "react";
import { ArrowRight, ChevronUp, History, Upload, X } from "lucide-react";
import type { Job, ResumeStatus } from "../types";
import type { MatchRecord } from "../lib/jobMatchStorage";
import { MAX_JOBS, type JobWorkspace } from "../lib/useJobWorkspace";
import { createJobMatch } from "../api/jobs";
import { FileUploader } from "./FileUploader";
import { JobDirectory } from "./JobDirectory";
import { Button, Dialog } from "./ui";

interface JobMatchPageProps {
  workspace: JobWorkspace;
  onStartMatch: (taskId: string, resumeId: string, name: string, status: ResumeStatus,
    jobIndex: Record<string, Job>, jobIds: string[]) => void;
  lastMatch: MatchRecord | null;
  onOpenLastMatch: () => void;
}

function Selection({ workspace, disabled }: { workspace: JobWorkspace; disabled: boolean }) {
  const { index, selected, toggleJob, clearSelection } = workspace;
  return (
    <section className="job-selection" aria-label="已选岗位">
      <header>
        <h2>已选岗位 <span className="muted num">{selected.length} / {MAX_JOBS}</span></h2>
        {!!selected.length && <Button variant="link" size="sm" disabled={disabled} onClick={clearSelection}>清空</Button>}
      </header>
      {selected.length ? (
        <ul>
          {selected.map(id => index[id] && (
            <li key={id}>
              <div><strong>{index[id].title}</strong><span>{index[id].company}</span></div>
              <Button size="icon" variant="ghost" aria-label={`移除 ${index[id].title}`}
                disabled={disabled} onClick={() => toggleJob(id)}><X size={17} /></Button>
            </li>
          ))}
        </ul>
      ) : <p className="muted">点击岗位即可加入清单。</p>}
    </section>
  );
}

export function JobMatchPage({ workspace, onStartMatch, lastMatch, onOpenLastMatch }: JobMatchPageProps) {
  const { selected, resume, upload, index, loading, error } = workspace;
  const [open, setOpen] = useState(false);
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState("");
  const pickRef = useRef<HTMLButtonElement>(null);
  const lock = useRef(false);
  // A delayed response must not switch views or write history after an identity change.
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const ready = !!resume && !upload.busy && !loading && !error && selected.length > 0 &&
    selected.length <= MAX_JOBS && selected.every(id => !!index[id]);
  const hint = upload.busy ? "等待简历解析" : !resume ? "请先上传简历" : !selected.length ?
    "请至少选择一个岗位" : workspace.atLimit ? "最多可选 50 个岗位" : "";

  async function submit() {
    if (!ready || lock.current || !resume) return;
    lock.current = true;
    setSending(true);
    setFailure("");
    try {
      const { task_id } = await createJobMatch(resume.resumeId, selected);
      if (!mounted.current) return;
      if (!task_id) throw new Error("未收到匹配任务，请重试。");
      onStartMatch(task_id, resume.resumeId, resume.name, resume.status ?? "need_review", index, selected);
    } catch (err) {
      setFailure(err instanceof Error ? err.message : "创建匹配任务失败，请重试。");
    } finally {
      lock.current = false;
      setSending(false);
    }
  }

  return (
    <div className="container-page jobs-page">
      <header className="page-heading">
        <div>
          <h1 className="page-title">选择岗位</h1>
          <p className="page-subtitle">选出感兴趣的岗位，用一份简历对比匹配度。全部可匹配含待核验岗位，首页速览只统计开放岗位。</p>
        </div>
        {lastMatch && <Button variant="link" onClick={onOpenLastMatch}><History size={17} />上次结果</Button>}
      </header>
      <div className="jobs-layout">
        <JobDirectory workspace={workspace} disabled={sending} />
        <aside className="jobs-sidebar surface">
          <h2>匹配简历</h2>
          <FileUploader triggerRef={pickRef} upload={upload} disabled={sending} />
          <div className="jobs-side-selection"><Selection workspace={workspace} disabled={sending} /></div>
          <div className="jobs-submit" data-empty={!selected.length} data-needs-file={!resume && !upload.busy}>
            <button type="button" className="jobs-mobile-list" aria-haspopup="dialog" onClick={() => setOpen(true)}>
              已选 {selected.length} 个岗位 <ChevronUp size={16} />
            </button>
            {!resume && !upload.busy && (
              <Button className="jobs-mobile-upload" onClick={() => pickRef.current?.click()}>
                <Upload size={17} />{upload.file || upload.taskId ? "更换文件" : "选择简历"}
              </Button>
            )}
            <Button className="jobs-start" disabled={!ready} onClick={submit} loading={sending}>
              {sending ? "正在提交…" : <>开始匹配 <ArrowRight size={17} /></>}
            </Button>
            {failure ? <p role="alert">{failure}</p> : hint && <p role="status">{hint}</p>}
          </div>
        </aside>
      </div>
      {open && <Dialog size="sm" title="选岗清单" onClose={() => setOpen(false)}
        footer={<Button onClick={() => setOpen(false)}>完成</Button>}>
        <Selection workspace={workspace} disabled={sending} />
      </Dialog>}
    </div>
  );
}
