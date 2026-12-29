import { IS_MOCK_MODE } from "./api/http";
import { HistoryPage as ServerHistory } from "./components/ServerHistory";
import { GrowthPage } from "./components/GrowthPage";
import { useEffect, useState } from "react";
import { createJobRecommendation } from "./api/jobs";
import { useAuth } from "./lib/useAuth";
import { useJobWorkspace } from "./lib/useJobWorkspace";
import {
  clearHistory,
  getStorageScope,
  loadHistory,
  rememberMatch,
  type MatchRecord,
  type StoredResume,
} from "./lib/jobMatchStorage";
import { Navigation, type Route } from "./components/Navigation";
import { HomePage } from "./components/HomePage";
import { JobMatchPage } from "./components/JobMatchPage";
import { JobResultPage } from "./components/JobResultPage";
import { HistoryPage } from "./components/HistoryPage";
import { AuthDialog } from "./components/AuthDialog";
import { Button, Dialog, EmptyState, Skeleton, ToastProvider, useToast } from "./components/ui";

function currentRoute(): Route {
  const hash = location.hash;
  if (hash === "#result") return "result";
  if (hash === "#jobs") return "jobs";
  if (hash === "#growth") return IS_MOCK_MODE ? "records" : "growth";
  if (hash === "#records") return "records";
  if (hash === "#interview" || hash.startsWith("#interview/")) return "interview";
  return "home";
}

export default function App() {
  const auth = useAuth();
  if (auth.status === "loading")
    return (
      <div className="container-page page-heading" role="status" aria-label="正在确认身份">
        <Skeleton style={{ height: 56 }} />
        <Skeleton style={{ height: 280, marginTop: 32 }} />
      </div>
    );
  if (auth.status === "error")
    return (
      <EmptyState title="暂时无法确认身份" description={auth.error}>
        <Button onClick={auth.refresh}>重新连接</Button>
      </EmptyState>
    );
  return (
    <ToastProvider>
      <Workspace key={auth.user?.id ?? "guest"} auth={auth} />
    </ToastProvider>
  );
}

function Workspace({ auth }: { auth: ReturnType<typeof useAuth> }) {
  const workspace = useJobWorkspace();
  const scope = getStorageScope();
  const [records, setRecords] = useState(loadHistory);
  const [route, setRoute] = useState(currentRoute);
  const [task, setTask] = useState<string | undefined>(() => history.state?.task);
  const [dialog, setDialog] = useState<"login" | "logout" | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [interview, setInterview] = useState(false);
  const notify = useToast();
  const lastMatch = records[0] ?? null;
  const match = task ? records.find((item) => item.taskId === task) : lastMatch;

  useEffect(() => {
    function sync() {
      setRoute(currentRoute());
      setTask(history.state?.task);
    }
    window.addEventListener("popstate", sync);
    window.addEventListener("hashchange", sync);
    return () => {
      window.removeEventListener("popstate", sync);
      window.removeEventListener("hashchange", sync);
    };
  }, []);
  useEffect(() => {
    setInterview(route === "interview");
    window.scrollTo(0, 0);
    document.getElementById("main-content")?.focus({ preventScroll: true });
  }, [route, task]);

  function navigate(next: Route, id = next === "result" || next === "interview" ? lastMatch?.taskId : undefined) {
    if (next === route && task === id) return;
    const hash = next === "home" ? "" : next === "interview" ? "#interview" : "#" + next;
    history.pushState(
      { task: id },
      "",
      location.pathname + location.search + hash,
    );
    setRoute(next);
    setTask(id);
    setInterview(next === "interview");
  }
  function open(record: MatchRecord) {
    // Ignore late replies from a previous account or an abandoned page.
    if (scope !== getStorageScope() || currentRoute() !== route) return;
    if (!record.taskId) throw new Error("未收到匹配任务，请重试。");
    setRecords(rememberMatch(record, records));
    navigate("result", record.taskId);
  }
  async function recommend(resume: StoredResume) {
    const { task_id } = await createJobRecommendation(resume.resumeId);
    open({
      taskId: task_id,
      resumeId: resume.resumeId,
      resumeName: resume.name,
      resumeStatus: resume.status ?? "need_review",
      jobIndex: {},
      jobIds: [],
      mode: "recommend",
      savedAt: Date.now(),
    });
  }
  async function logout() {
    setBusy(true);
    try {
      await auth.logout();
    } catch (err) {
      setError(err instanceof Error ? err.message : "退出失败，请重试");
    } finally {
      setBusy(false);
    }
  }
  const onHome = () => navigate("home");
  const onBrowse = () => navigate("jobs");
  const shared = {
    workspace,
    lastMatch,
    onOpenLastMatch: () => navigate("result"),
    onContinueInterview: lastMatch ? () => navigate("interview", lastMatch.taskId) : undefined,
  };
  return (
    <>
      <div hidden={interview} className="contents">
        <Navigation
          current={route}
          navigate={navigate}
          auth={auth}
          onLogin={() => setDialog("login")}
          onLogout={() => {
            setError("");
            setDialog("logout");
          }}
        />
      </div>
      <main id="main-content" tabIndex={-1} key={route === "interview" ? "result" : route} className={interview ? "is-immersive" : "fade-in"}>
        {route === "home" && <HomePage {...shared} onBrowse={onBrowse} onRecommend={recommend} />}
        {route === "jobs" && (
          <JobMatchPage
            {...shared}
            onStartMatch={(taskId, resumeId, resumeName, resumeStatus, index, jobIds) =>
              open({
                taskId,
                resumeId,
                resumeName,
                resumeStatus,
                jobIds,
                jobIndex: Object.fromEntries(jobIds.map((id) => [id, index[id]])),
                savedAt: Date.now(),
                mode: "manual",
              })
            }
          />
        )}
        {route === "growth" && <GrowthPage key={task} initialId={task} />}
        {route === "records" && !IS_MOCK_MODE && (
          <div className="container-page">
            <Button variant="secondary" onClick={() => navigate("growth")}>我的成长中心</Button>
            <ServerHistory authenticated={!!auth.user} onOpenMatch={open}
              onOpenGrowth={id => navigate("growth", id)}
              onBrowse={onBrowse}
              onContinueInterview={() => lastMatch && navigate("interview", lastMatch.taskId)}
              onUseResume={entry => {
                if (!entry.ingest_task_id || workspace.upload.uploading) return;
                workspace.upload.restore(entry.ingest_task_id);
                onBrowse();
              }} />
          </div>
        )}
        {route === "records" && IS_MOCK_MODE && (
          <HistoryPage
            records={records}
            resume={workspace.resume}
            onHome={onHome}
            onBrowse={onBrowse}
            onOpen={(record) => navigate("result", record.taskId)}
            onClear={() => {
              clearHistory();
              setRecords([]);
              notify("已清空匹配记录");
            }}
          />
        )}
        {(route === "result" || route === "interview") &&
          (match ? (
            <JobResultPage
              key={match.taskId}
              {...match}
              onOpenGrowth={id => navigate("growth", id)}
              interviewOpen={interview || route === "interview"}
              onInterviewOpenChange={(open) => {
                setInterview(open);
                navigate(open ? "interview" : "result", match.taskId);
              }}
              onReset={onBrowse}
              onRestart={(taskId) => open({ ...match, taskId, savedAt: Date.now() })}
            />
          ) : (
            <EmptyState title="暂无匹配结果" description="上传简历获取推荐，或先选择感兴趣的岗位。">
              <Button onClick={workspace.resume ? onBrowse : onHome}>
                {workspace.resume ? "选择岗位" : "去上传简历"}
              </Button>
            </EmptyState>
          ))}
      </main>
      {dialog === "login" &&
        (auth.unavailable ? (
          <Dialog title="账号服务暂未开放" onClose={() => setDialog(null)}>
            可以继续以游客身份使用。
          </Dialog>
        ) : (
          <AuthDialog
            onLogin={auth.login}
            onRegister={auth.register}
            onClose={() => setDialog(null)}
            onSuccess={() => notify("已切换到个人空间")}
          />
        ))}
      {dialog === "logout" && (
        <Dialog
          title="退出登录？"
          size="sm"
          busy={busy}
          onClose={() => setDialog(null)}
          footer={
            <>
              <Button variant="secondary" disabled={busy} onClick={() => setDialog(null)}>
                取消
              </Button>
              <Button variant="danger" loading={busy} onClick={logout}>
                确认退出
              </Button>
            </>
          }
        >
          退出后将回到游客空间。再次登录此账号可查看本机保留的记录。
          {error && <p role="alert">{error}</p>}
        </Dialog>
      )}
    </>
  );
}
