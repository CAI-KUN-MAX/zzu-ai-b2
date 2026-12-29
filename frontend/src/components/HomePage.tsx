import { useMemo, useRef, useState } from "react";
import { ArrowRight, ChevronRight, History, Sparkles } from "lucide-react";
import { PREVIEW_SIZE, selectJobPreview } from "../lib/jobPreview";
import type { StoredJobMatch, StoredResume } from "../lib/jobMatchStorage";
import type { JobWorkspace } from "../lib/useJobWorkspace";
import type { Job } from "../types";
import { FileUploader } from "./FileUploader";
import { JobJdDialog } from "./JobJdDialog";
import { JobPreviewGrid } from "./JobPreviewGrid";
import { ResumeArt } from "./ResumeArt";
import { Button, Skeleton, useToast } from "./ui";
import "../styles/home.css";

interface HomePageProps {
  workspace: JobWorkspace;
  onBrowse: () => void;
  onRecommend: (resume: StoredResume) => Promise<void>;
  lastMatch: Omit<StoredJobMatch, "version"> | null;
  onOpenLastMatch: () => void;
  onContinueInterview?: () => void;
}

function JobPreview({ workspace, onBrowse }: Pick<HomePageProps, "workspace" | "onBrowse">) {
  const { jobs, selected, loading, error, retry, toggleJob, atLimit } = workspace;
  const [shuffleKey, setShuffleKey] = useState(0);
  const available = useMemo(() => selectJobPreview(jobs), [jobs, shuffleKey]);
  const [detail, setDetail] = useState<Job | null>(null);
  const toast = useToast();
  const chosen = !!detail && selected.includes(detail.job_id);

  return (
    <section className="home-preview" aria-label="岗位速览">
      <header>
        <h2>岗位速览</h2>
        {available.count > 0 && (
          <span className="muted num">{available.count} 个开放岗位 · {available.categories} 类专业（选岗页含待核验岗位）</span>
        )}
        {available.jobs.length > 0 && (
          <Button variant="link" className="preview-shuffle" onClick={() => setShuffleKey((value) => value + 1)}>
            换一批
          </Button>
        )}
        <Button variant="link" onClick={onBrowse}>查看全部 <ChevronRight size={16} /></Button>
      </header>
      {loading ? (
        <div className="preview-loading" aria-busy="true" aria-label="正在加载岗位">
          {Array.from({ length: PREVIEW_SIZE }, (_, key) => <Skeleton key={key} />)}
        </div>
      ) : available.jobs.length ? (
        <JobPreviewGrid jobs={available.jobs} selectedIds={selected} onOpen={setDetail} />
      ) : (
        <p className="muted">{error || "暂无开放岗位。"} <Button variant="link" onClick={retry}>重新加载</Button></p>
      )}
      {detail && (
        <JobJdDialog
          job={detail}
          selected={chosen}
          disabled={!chosen && atLimit}
          onToggle={() => {
            toggleJob(detail.job_id);
            toast(chosen ? "已取消选择" : "已加入选岗清单");
          }}
          onClose={() => setDetail(null)}
        />
      )}
    </section>
  );
}

export function HomePage({ workspace, onBrowse, onRecommend, lastMatch, onOpenLastMatch, onContinueInterview }: HomePageProps) {
  const { resume, upload, selected } = workspace;
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<string>();
  const inFlight = useRef(false);
  const returning = !!resume && lastMatch?.resumeId === resume.resumeId;

  async function recommend() {
    if (inFlight.current || !resume) return;
    inFlight.current = true;
    setWorking(true);
    setError(undefined);
    try {
      await onRecommend(resume);
    } catch (err) {
      setError(err instanceof Error ? err.message : "推荐失败，请稍后重试。");
    } finally {
      setWorking(false);
      inFlight.current = false;
    }
  }

  const title = returning ? "继续上次匹配" : resume ? "简历已就绪" : "找到适合你的岗位";
  const description = returning
    ? "查看简历诊断，针对心仪岗位练习五轮模拟面试。"
    : resume ? "根据你的经历获取推荐，或自行选择岗位进行匹配。"
    : "上传简历，获取岗位推荐与简历诊断。";

  return (
    <div className="container-page offer-home">
      <FileUploader
        upload={upload}
        disabled={working}
        heading={
          <>
            <div className="home-art" aria-hidden="true"><ResumeArt /></div>
            <div key={title} className="home-copy fade-in">
              <h1>{title}</h1>
              <p>{description}</p>
            </div>
          </>
        }
        primary={resume && (returning ? (
          <Button size="lg" onClick={onOpenLastMatch} disabled={working}>
            查看匹配结果 <ArrowRight size={19} />
          </Button>
        ) : (
          <Button size="lg" onClick={recommend} loading={working}>
            {!working && <Sparkles size={19} />}{working ? "正在获取推荐…" : "为我推荐岗位"}
          </Button>
        ))}
        secondary={<>
          {returning && <Button variant="link" onClick={recommend} loading={working}>重新推荐</Button>}
          <Button variant="link" className="browse-link" onClick={onBrowse} disabled={working}>
            自主选岗{selected.length ? `（${selected.length}）` : ""}<ChevronRight size={18} />
          </Button>
        </>}
      />
      {resume && error && (
        <div className="home-notice" role="alert">
          <span>{error}</span>
          <Button variant="link" size="sm" onClick={recommend}>重试</Button>
        </div>
      )}
      {resume && lastMatch && lastMatch.resumeId === resume.resumeId && !returning && !upload.busy && (
        <button className="home-notice" type="button" onClick={onOpenLastMatch}>
          <History size={16} /><span>上次匹配 · {lastMatch.resumeName}</span>
          <strong>查看结果</strong><ChevronRight size={16} />
        </button>
      )}
      {resume && lastMatch && onContinueInterview && (
        <button className="home-notice" type="button" onClick={onContinueInterview}>
          <History size={16} /><span>继续模拟面试</span>
          <strong>进入面试</strong><ChevronRight size={16} />
        </button>
      )}
      <JobPreview workspace={workspace} onBrowse={onBrowse} />
    </div>
  );
}
