import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { IS_MOCK_MODE } from "./api/http";
import { useAuth } from "./lib/useAuth";
import { loadJobCatalogue } from "./lib/jobCatalogue";
import { listJobs } from "./api/jobs";
import { DOCUMENT_ACCEPT, IMAGE_ACCEPT, getIngestTask, uploadResumes, validateFiles } from "./api/resumes";
import { HistoryPage } from "./components/HistoryPage";
import type { HistoryEntry } from "./api/history";
import { JobCarousel } from "./components/JobCarousel";
import { JobJdDialog } from "./components/JobJdDialog";
import { JobMatchPage, type JobMatchDraft } from "./components/JobMatchPage";
import { JobResultPage } from "./components/JobResultPage";
import { AuthDialog } from "./components/AuthDialog";
import { OfferMark } from "./components/icons";
import { useTask } from "./lib/useTask";
import {
  type StoredJobMatch,
  loadDraft,
  loadLastMatch,
  loadLastResume,
  type StoredResume,
  saveDraft,
  saveLastMatch,
  saveLastResume,
} from "./lib/jobMatchStorage";
import type { IngestTask, Job, ResumeStatus } from "./types";

/**
 * 主导航收敛为「岗位匹配」一条链路：上传简历 → 选岗位 → 排序结果 → 详情（诊断 + 面试）。
 * 文本诊断与简历筛选的页面文件仍在仓库里，只是不再作为主导航入口。
 */
type MatchRecord = Omit<StoredJobMatch, "version">;
type View = { name: "home" } | { name: "job" } | { name: "records" } | ({ name: "jobResult" } & MatchRecord);

/** 结果页挂在 #result 上：刷新能恢复，手机返回手势能回到选岗页 */
const RESULT_HASH = "#result";

function initialView(last: MatchRecord | null): View {
  if (window.location.hash === RESULT_HASH && last) return { name: "jobResult", ...last };
  return { name: "home" };
}

/** 随机展示岗位，并优先让不同企业露面。 */
function previewJobs(jobs: Job[], limit: number) {
  const shuffled = [...jobs];
  for (let i = shuffled.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [shuffled[i], shuffled[j]] = [shuffled[j], shuffled[i]];
  }
  const seen = new Set<string>();
  const first: Job[] = [];
  const rest: Job[] = [];
  shuffled.forEach((job) => {
    if (seen.has(job.company)) {
      rest.push(job);
    } else {
      seen.add(job.company);
      first.push(job);
    }
  });
  return [...first, ...rest].slice(0, limit);
}

function clearHash() {
  if (window.location.hash) {
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
  }
}

export default function App() {
  const auth = useAuth();
  const [authDialog, setAuthDialog] = useState<"login" | "register" | null>(null);
  const [authActionError, setAuthActionError] = useState<string | null>(null);
  const [lastMatch, setLastMatch] = useState<MatchRecord | null>(null);
  const [view, setView] = useState<View>({ name: "home" });
  const [interviewOpen, setInterviewOpen] = useState(false);
  // 从侧栏或浏览器后退离开结果页，面试也算结束；回来时先看到结果
  useEffect(() => {
    if (view.name !== "jobResult") setInterviewOpen(false);
  }, [view.name]);
  const [homeJobs, setHomeJobs] = useState<Job[]>([]);
  const [recentResume, setRecentResume] = useState<StoredResume | null>(null);
  const uploadInputRef = useRef<HTMLInputElement>(null);
  const [homeUploading, setHomeUploading] = useState(false);
  const [homeUploadError, setHomeUploadError] = useState<string | null>(null);
  const [homeUploadTask, setHomeUploadTask] = useState<string | null>(null);
  const { data: homeIngest, error: homePollError, polling: homePolling, retry: retryHomeIngest } = useTask<IngestTask>(getIngestTask, homeUploadTask);
  const [homeTotal, setHomeTotal] = useState<number | null>(null);
  const [homeCategories, setHomeCategories] = useState<number | null>(null);
  const [homeCatalogueStatus, setHomeCatalogueStatus] = useState<"loading" | "error" | "ready">("loading");
  const [homeJdJob, setHomeJdJob] = useState<Job | null>(null);
  // 草稿只在切页时读一次，用 ref 存避免每次勾选都让 App 重渲染
  const draftRef = useRef<JobMatchDraft>({ resumeTaskId: null, selected: [], files: [] });
  // hashchange 回调里要读最新的可恢复记录，不能依赖闭包里的初始值
  const lastMatchRef = useRef<MatchRecord | null>(lastMatch);
  lastMatchRef.current = lastMatch;

  // 等登录态确认并切换 storageScope 后再读取对应用户的本地缓存，避免已登录用户刷新串读游客记录
  useEffect(() => {
    if (auth.status !== "authenticated" && auth.status !== "anonymous") return;
    const scopedMatch = loadLastMatch();
    const scopedResume = loadLastResume();
    const scopedDraft = loadDraft();
    setLastMatch(scopedMatch);
    setRecentResume(scopedResume);
    draftRef.current = { ...scopedDraft, files: [] };
    setView((current) => {
      if (current.name === "home" && window.location.hash === RESULT_HASH && scopedMatch) {
        return initialView(scopedMatch);
      }
      if (current.name === "jobResult" && (!scopedMatch || current.taskId !== scopedMatch.taskId)) {
        return scopedMatch ? initialView(scopedMatch) : { name: "home" };
      }
      return current;
    });
  }, [auth.status, auth.user?.username]);

  useEffect(() => {
    if (!homeUploadTask || homeIngest?.status !== "succeeded") return;
    const resume = homeIngest.items[0];
    if (!resume || (resume.status !== "ready" && resume.status !== "need_review")) {
      setHomeUploadError(resume?.error?.message || "简历解析未完成，请检查文件后重试");
      return;
    }
    const saved: StoredResume = { resumeId: resume.resume_id, name: resume.name, status: resume.status, savedAt: Date.now() };
    saveLastResume(saved);
    setRecentResume(saved);
    draftRef.current = { ...draftRef.current, resumeTaskId: homeUploadTask, files: [] };
    saveDraft({ resumeTaskId: homeUploadTask, selected: draftRef.current.selected });
  }, [homeIngest, homeUploadTask]);

  async function handleHomeFile(file: File | undefined) {
    if (!file || homeUploading || homePolling) return;
    const validation = validateFiles([file]);
    setHomeUploadError(validation.errors[0] ?? null);
    if (!validation.ok.length) return;
    setHomeUploadTask(null);
    setHomeUploading(true);
    try {
      const { task_id } = await uploadResumes(validation.ok);
      setHomeUploadTask(task_id);
    } catch (err) {
      setHomeUploadError(err instanceof Error ? err.message : "上传失败，请重试");
    } finally {
      setHomeUploading(false);
    }
  }

  // 切换页面时回到顶部
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [view.name]);

  useEffect(() => {
    let cancelled = false;
    setHomeCatalogueStatus("loading");
    // 总量与分类覆盖取自完整目录，速览仍优先展示开放岗位。
    loadJobCatalogue(listJobs).then((data) => {
      if (cancelled) return;
      setHomeJobs(data.items.filter((job) => job.application_status === "open"));
      setHomeTotal(data.total);
      setHomeCategories(new Set(data.items.map((job) => job.category)).size);
      setHomeCatalogueStatus("ready");
    }).catch(() => {
      if (!cancelled) {
        setHomeJobs([]);
        setHomeTotal(null);
        setHomeCategories(null);
        setHomeCatalogueStatus("error");
      }
    });
    return () => { cancelled = true; };
  }, []);

  // 从选岗页传完简历回到首页，要能立刻看到最新那份
  useEffect(() => {
    if (view.name === "home") setRecentResume(loadLastResume());
  }, [view.name]);

  const previewList = useMemo(() => previewJobs(homeJobs, 12), [homeJobs]);
  const [jobsExpanded, setJobsExpanded] = useState(false);

  // 刷新时带着 #result 但已没有可恢复的记录，去掉这个无效 hash
  useEffect(() => {
    if (view.name !== "jobResult" && window.location.hash === RESULT_HASH) clearHash();
    // 只在首次挂载时检查
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /**
   * 浏览器前进/后退（含手机返回手势）。
   * 之前只处理了「离开 #result」，所以 Back 再 Forward 时 URL 回到 #result
   * 但页面还停在选岗页 —— 这里两个方向都要处理。
   */
  useEffect(() => {
    const onHashChange = () => {
      if (window.location.hash === RESULT_HASH) {
        const match = lastMatchRef.current;
        if (match) {
          setView({ name: "jobResult", ...match });
        } else {
          // 没有可信记录就不进结果页，顺手清掉 hash，避免停在空页
          clearHash();
          setView({ name: "job" });
        }
        return;
      }
      setView({ name: "home" });
    };

    window.addEventListener("hashchange", onHashChange);
    window.addEventListener("popstate", onHashChange);
    return () => {
      window.removeEventListener("hashchange", onHashChange);
      window.removeEventListener("popstate", onHashChange);
    };
  }, []);

  const handleDraftChange = useCallback((draft: JobMatchDraft) => {
    draftRef.current = draft;
    saveDraft({ resumeTaskId: draft.resumeTaskId, selected: draft.selected });
  }, []);

  /** 首页岗位详情里勾选：写进选岗草稿，到选岗页时已经是选中状态 */
  function toggleHomeJob(jobId: string) {
    const { selected } = draftRef.current;
    handleDraftChange({
      ...draftRef.current,
      selected: selected.includes(jobId) ? selected.filter((id) => id !== jobId) : [...selected, jobId],
    });
  }

  function openResult(match: MatchRecord) {
    setInterviewOpen(false);
    setLastMatch(match);
    lastMatchRef.current = match;
    saveLastMatch(match);
    setView({ name: "jobResult", ...match });
    if (window.location.hash !== RESULT_HASH) window.location.hash = RESULT_HASH;
  }

  function handleStartJobMatch(
    taskId: string,
    resumeId: string,
    resumeName: string,
    resumeStatus: ResumeStatus,
    jobIndex: Record<string, Job>,
    jobIds: string[]
  ) {
    const picked = Object.fromEntries(
      jobIds.filter((id) => jobIndex[id]).map((id) => [id, jobIndex[id]])
    ) as Record<string, Job>;
    openResult({
      taskId,
      resumeId,
      resumeName,
      resumeStatus,
      jobIds,
      jobIndex: picked,
      savedAt: Date.now(),
    });
  }

  /**
   * 一键进入选岗页，由该页发起并展示后端推荐进度。
   * 分数、排序、匹配理由全部来自后端，前端不生成任何分数。
   */
  function handleRecommend() {
    clearHash();
    setView({ name: "job" });
  }

  function useHistoryResume(entry: HistoryEntry) {
    if (!entry.ingest_task_id || !entry.resume_id || !entry.resume_name ||
        (entry.resume_status !== "ready" && entry.resume_status !== "need_review")) return;
    handleDraftChange({ ...draftRef.current, resumeTaskId: entry.ingest_task_id, files: [] });
    const saved: StoredResume = { resumeId: entry.resume_id, name: entry.resume_name,
      status: entry.resume_status, savedAt: Date.now() };
    saveLastResume(saved);
    setRecentResume(saved);
    clearHash();
    setView({ name: "job" });
  }

  /** 身份变了就整页重载：内存里的简历、匹配、会话都要按新身份重来 */
  async function handleLogout() {
    if (authActionError) setAuthActionError(null);
    try {
      await auth.logout();
      window.location.reload();
    } catch (err) {
      setAuthActionError(err instanceof Error ? err.message : "退出失败，请稍后再试");
    }
  }

  function handleReset() {
    clearHash();
    setView({ name: "job" });
  }

  return (
    <div className="offer-page">
      <div className="offer-shell">
        <aside className="offer-sidebar">
          <button className="offer-brand" type="button" onClick={() => { clearHash(); setView({ name: "home" }); }} aria-label="Offer 首页">
            <span className="offer-logo"><OfferMark /></span><span>Offer<small>你的求职搭子</small></span>
          </button>
          <nav className="offer-nav" aria-label="主导航">
            <button className={view.name === "home" ? "active" : ""} onClick={() => { clearHash(); setView({ name: "home" }); }}><span>⌂</span>首页</button>
            <button className={view.name === "job" ? "active" : ""} onClick={() => { clearHash(); setView({ name: "job" }); }}><span>▦</span>选择岗位</button>
            <button className={view.name === "jobResult" && !interviewOpen ? "active" : ""} onClick={() => lastMatch && openResult(lastMatch)} disabled={!lastMatch}><span>◉</span>匹配结果</button>
            <button className={view.name === "jobResult" && interviewOpen ? "active" : ""} onClick={() => lastMatch && !(view.name === "jobResult" && interviewOpen) && openResult(lastMatch)} disabled={!lastMatch} title={lastMatch ? "先选择结果中的岗位开始面试" : "完成匹配后开始面试"}><span>♬</span>模拟面试</button>
            <button className={view.name === "records" ? "active" : ""} onClick={() => { clearHash(); setView({ name: "records" }); }}><span>▤</span>记录</button>
          </nav>
          <div className="offer-sidebar-note">
            {auth.status === "authenticated"
              ? "记录跟随账号，换设备登录也能看到。"
              : "游客历史可在当前浏览器回看；清除 Cookie 后可能无法找回。"}
          </div>
        </aside>
        <div className="offer-content">
          <header className="offer-topbar">
            <span>简历与岗位匹配</span>
            <span className="topbar-account">
              {auth.status === "loading" ? (
                <span className="topbar-hint">正在确认登录状态…</span>
              ) : auth.status === "error" ? (
                <button type="button" className="topbar-link" onClick={() => void auth.refresh()}>
                  身份确认失败，重试
                </button>
              ) : auth.status === "authenticated" && auth.user ? (
                <>
                  <span className="topbar-user" title={auth.user.username}>
                    <i>{auth.user.username.slice(0, 1).toUpperCase()}</i>
                    {auth.user.username}
                  </span>
                  <button type="button" className="topbar-link" onClick={() => void handleLogout()}>退出</button>
                </>
              ) : (
                <>
                  {IS_MOCK_MODE ? <span className="topbar-hint">演示数据</span> : null}
                  <button type="button" className="topbar-link" onClick={() => setAuthDialog("login")}>
                    登录 / 注册
                  </button>
                </>
              )}
            </span>
          </header>
          {view.name === "home" ? (
            <main className="offer-dashboard">
              <section className="dashboard-panel dashboard-main">
                <span className="offer-eyebrow">YOUR CAREER, YOUR WAY</span>
                <h1>今天想投什么岗位？</h1>

                <div className="dashboard-resume">
                  <span className="picker-logo">▤</span>
                  <span>
                    <strong>{recentResume?.name || "先上传一份简历"}</strong>
                    <small>
                      {recentResume
                        ? "已解析，可以直接让我按经历推荐岗位"
                        : "支持 PDF、DOCX、PNG 和 JPG"}
                    </small>
                  </span>
                  <button type="button" disabled={homeUploading || homePolling} onClick={() => uploadInputRef.current?.click()}>
                    {recentResume ? "换一份" : "去上传"} →
                  </button>
                  <input ref={uploadInputRef} type="file" hidden accept={`${DOCUMENT_ACCEPT},${IMAGE_ACCEPT}`} onChange={(event) => { void handleHomeFile(event.target.files?.[0]); event.target.value = ""; }} />
                </div>
                {homeUploading || homePolling ? <p className="dashboard-hint" role="status">正在上传并解析简历，请稍候…</p> : null}
                {homeUploadError || homePollError ? <p className="dashboard-error" role="alert">{homeUploadError || homePollError}{homePollError && homeUploadTask ? <button type="button" onClick={retryHomeIngest}>重新获取</button> : null}</p> : null}

                {/* 主操作：一键推荐，不需要先选岗位 */}
                <button
                  type="button"
                  className="offer-primary dashboard-cta"
                  onClick={handleRecommend}
                  disabled={homeUploading || homePolling}
                >
                  一键推荐岗位
                  <span>→</span>
                </button>

                {!recentResume ? (
                  <p className="dashboard-hint">上传简历后会自动推荐，也可以先进入页面挑选岗位。</p>
                ) : null}

                {lastMatch ? (
                  <button className="dashboard-last" onClick={() => openResult(lastMatch)}>
                    上次{lastMatch.mode === "recommend" ? "推荐" : `匹配 · ${lastMatch.jobIds.length} 个岗位`}
                    <span>查看结果 →</span>
                  </button>
                ) : null}

                <div className="dashboard-stats">
                  <span>
                    {homeCatalogueStatus === "loading" ? (
                      "岗位库正在加载…"
                    ) : homeCatalogueStatus === "error" ? (
                      "岗位目录暂时不可用，请刷新重试"
                    ) : (
                      <>岗位库共 <b>{homeTotal ?? "—"}</b> 个岗位，覆盖 <b>{homeCategories ?? "—"}</b> 类专业</>
                    )}
                  </span>
                </div>
              </section>

              <section className="dashboard-panel dashboard-wide" aria-label="岗位速览">
                <div className="dashboard-heading">
                  <h2>岗位速览</h2>
                  <div className="dashboard-heading-actions">
                    {previewList.length > 6 ? (
                      <button className="dashboard-link" onClick={() => setJobsExpanded((value) => !value)}>
                        {jobsExpanded ? "收起" : `展开全部 ${previewList.length} 个`}
                      </button>
                    ) : null}
                    <button className="dashboard-link" onClick={() => setView({ name: "job" })}>
                      查看全部 →
                    </button>
                  </div>
                </div>
                {homeCatalogueStatus === "loading" ? (
                  <p className="dashboard-copy" aria-busy="true">正在加载岗位速览…</p>
                ) : homeCatalogueStatus === "error" ? (
                  <p className="dashboard-copy">岗位目录暂时不可用，请稍后刷新重试。</p>
                ) : homeJobs.length ? (
                  <JobCarousel
                    jobs={jobsExpanded ? previewList : previewList.slice(0, 6)}
                    selectedIds={draftRef.current.selected}
                    onOpen={setHomeJdJob}
                  />
                ) : (
                  <p className="dashboard-copy">当前暂无可展示的开放岗位。</p>
                )}
              </section>

              <section className="dashboard-panel dashboard-practice" aria-label="今日练习">
                <div>
                  <h2>今日练习</h2>
                  <p className="dashboard-copy">
                    {lastMatch
                      ? "针对上次选中的岗位继续练习五轮模拟面试。"
                      : "先完成岗位匹配，再针对选中的岗位进行五轮练习。"}
                  </p>
                </div>
                <button
                  className="dashboard-link"
                  onClick={() => (lastMatch ? openResult(lastMatch) : setView({ name: "job" }))}
                >
                  {lastMatch ? "继续练习 →" : "去选择岗位 →"}
                </button>
              </section>
            </main>
          ) : view.name === "records" ? (
            <HistoryPage authenticated={auth.status === "authenticated"} onOpenMatch={openResult} onUseResume={useHistoryResume} />
          ) : view.name === "job" ? (
          <JobMatchPage
            onStartMatch={handleStartJobMatch}
            draft={draftRef.current}
            onDraftChange={handleDraftChange}
            lastMatch={
              lastMatch
                ? {
                    resumeName: lastMatch.resumeName,
                    jobCount: lastMatch.jobIds.length,
                    savedAt: lastMatch.savedAt,
                  }
                : null
            }
            onOpenLastMatch={() => lastMatch && openResult(lastMatch)}
          />
        ) : (
          <JobResultPage
            // 重新发起后换了任务，整页重置（详情、计时等不能沿用旧任务）
            key={view.taskId}
            taskId={view.taskId}
            resumeId={view.resumeId}
            resumeName={view.resumeName}
            resumeStatus={view.resumeStatus}
            jobIndex={view.jobIndex}
            jobIds={view.jobIds}
            mode={view.mode}
            onReset={handleReset}
            onRestart={(taskId) => openResult({ ...view, taskId, savedAt: Date.now() })}
            interviewOpen={interviewOpen}
            onInterviewOpenChange={setInterviewOpen}
          />
        )}
        </div>
        {homeJdJob ? (
          <JobJdDialog
            job={homeJdJob}
            selected={draftRef.current.selected.includes(homeJdJob.job_id)}
            onToggle={() => toggleHomeJob(homeJdJob.job_id)}
            onClose={() => setHomeJdJob(null)}
          />
        ) : null}
        {authDialog ? (
          <AuthDialog
            initialMode={authDialog}
            onLogin={auth.login}
            onRegister={auth.register}
            onClose={() => setAuthDialog(null)}
            onSuccess={() => {
              setAuthDialog(null);
              window.location.reload();
            }}
          />
        ) : null}
        <div className="offer-mobile-nav" aria-label="移动导航">
          <button onClick={() => { clearHash(); setView({ name: "home" }); }}>⌂<small>首页</small></button>
          <button onClick={() => { clearHash(); setView({ name: "job" }); }}>▦<small>选岗</small></button>
          <button onClick={() => lastMatch && openResult(lastMatch)} disabled={!lastMatch}>◉<small>结果</small></button>
          <button onClick={() => { clearHash(); setView({ name: "records" }); }}>▤<small>记录</small></button>
        </div>
      </div>
    </div>
  );
}
