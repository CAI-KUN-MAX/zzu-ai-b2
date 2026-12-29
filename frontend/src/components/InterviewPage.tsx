import { useEffect, useRef, useState } from "react";
import { ArrowRight, ChevronLeft, ChevronRight, CircleAlert, FileText, MessagesSquare } from "lucide-react";
import type { InterviewSession, ResumeStatus } from "../types";
import { IS_MOCK_MODE } from "../api/http";
import { ANSWER_MAX } from "../api/interviews";
import { useSpeechRecognition } from "../lib/useSpeechRecognition";
import { Button, Dialog } from "./ui";
import { AnswerEditor } from "./interview/AnswerEditor";
import { InterviewerOrb, type OrbState } from "./interview/InterviewerOrb";
import { InterviewReview, ReviewDialog } from "./interview/InterviewReview";
import { useInterview, useReport, type InterviewController } from "./interview/useInterview";
import { displayInterviewQuestion, ResumeParseViewer } from "./ResumeParseViewer";
import "../styles/interview.css";

interface InterviewPageProps {
  resumeId: string;
  resumeName: string;
  resumeStatus: ResumeStatus;
  jdText: string;
  jobTitle?: string;
  confirmedTips?: string[];
  onOpenGrowth: (id: string) => void;
  onExit: (confirmedTips?: string[]) => void;
}

// Only the invitation uses the contracted default. The session owns its progress.
const DEFAULT_MAX_ROUNDS = 5;

function Progress({ session }: { session: InterviewSession }) {
  const { round, max_rounds: total, status } = session;
  const completed = status === "completed" ? round : round - 1;
  const label = status === "completed" ? `已完成 ${completed} 轮` : `第 ${round} / ${total} 轮`;
  return (
    <div className="iv-progress" role="progressbar" aria-label="面试进度" aria-valuenow={completed}
      aria-valuemin={0} aria-valuemax={total} aria-valuetext={label}>
      <span>{label}</span>
      <div>{Array.from({ length: total }, (_, index) => (
        <i key={index} data-step={index < completed ? "done" : index === completed ? "current" : "next"} />
      ))}</div>
    </div>
  );
}

type WelcomeProps = Pick<InterviewPageProps, "resumeName" | "resumeStatus" | "resumeId"> & {
  job: string;
  interview: InterviewController;
};

function Welcome({ resumeId, resumeName, resumeStatus, job, interview }: WelcomeProps) {
  const { pending, failure, start, recover } = interview;
  return (
    <div className="iv-welcome fade-in">
      <p className="iv-invitation">围绕这份简历练习 {DEFAULT_MAX_ROUNDS} 轮，每次回答后都有反馈。</p>
      <p className="iv-file"><FileText size={17} /><span>{resumeName}</span></p>
      {resumeStatus === "need_review" && (
        <p className="iv-warning"><CircleAlert size={17} />解析结果建议人工核对，请先查看解析原文。</p>
      )}
      <ResumeParseViewer resumeId={resumeId} />
      {failure && <p className="iv-error" role="alert">{failure.message}</p>}
      <div className="iv-actions">
        {failure?.recoverable && <Button variant="secondary" onClick={recover}>重试恢复</Button>}
        <Button size="lg" onClick={start} disabled={!!pending} loading={!!pending}>
          {pending === "recover" ? "正在恢复面试…" : pending === "create" ? "正在出题…" : <>开始第 1 轮<ArrowRight size={19} /></>}
        </Button>
      </div>
      <p className="iv-note">{IS_MOCK_MODE ? "本次使用示例问题与反馈，仅供体验。" : "AI 生成的问题和反馈仅供练习，不代表录用判断。"}</p>
      <p className="sr-only">目标岗位为{job}</p>
    </div>
  );
}

export function InterviewPage({
  resumeId, resumeName, resumeStatus, jobTitle, jdText, confirmedTips, onExit, onOpenGrowth,
}: InterviewPageProps) {
  const interview = useInterview(resumeId, jdText);
  const { session, rounds, pending, setAnswer, words } = interview;
  const active = session?.status === "active";
  const complete = session?.status === "completed";
  const reportState = useReport(complete ? session.interview_id : undefined);
  const [choices, setChoices] = useState<Record<string, boolean>>({});
  const [dialog, setDialog] = useState<"review" | "exit" | null>(null);
  const [replying, setReplying] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const speech = useSpeechRecognition({
    onFinal: (text) => setAnswer((previous) => {
      const merged = previous.trim() ? `${previous.trimEnd()} ${text}` : text;
      return merged.slice(0, ANSWER_MAX + 200);
    }),
  });

  const question = session?.question;
  useEffect(() => {
    speech.reset();
    window.scrollTo({ top: 0, behavior: "instant" });
    heading.current?.focus({ preventScroll: true });
    if (!question) return;
    // The reveal starts only once the server has returned a question.
    setReplying(true);
    const timer = window.setTimeout(() => setReplying(false), 320);
    return () => window.clearTimeout(timer);
  }, [question, complete, speech.reset]);

  const checked = { ...choices };
  for (const { round, resume_suggestions } of reportState.report?.rounds ?? []) {
    resume_suggestions.forEach((tip, index) => {
      checked[`${round}-${index}`] ??= confirmedTips?.includes(tip) ?? false;
    });
  }

  function exit() {
    speech.stop();
    const tips = reportState.report?.rounds.flatMap(({ round, resume_suggestions }) =>
      resume_suggestions.filter((_, index) => checked[`${round}-${index}`]));
    onExit(tips);
  }

  function requestExit() {
    if (!words && !pending) return exit();
    speech.stop();
    setDialog("exit");
  }

  const firstLine = jdText.split("\n").find((line) => line.trim()) ?? jdText;
  const job = jobTitle || (firstLine.length > 48 ? `${firstLine.slice(0, 48)}…` : firstLine);
  const orb: OrbState = pending ? "thinking" : complete ? "complete" : !active ? "ready"
    : dialog === "review" ? "feedback" : speech.status === "listening" ? "listening"
    : words ? "typing" : replying ? "reply" : "waiting";

  const status = pending ? pending === "recover" ? "正在恢复面试" : "正在思考"
    : orb === "listening" ? "正在识别" : orb === "typing" ? "正在作答" : "等待回答";

  return (
    <section className="iv-page container-page" data-phase={session?.status ?? "welcome"} aria-label="模拟面试">
      <div className="iv-header">
        <Button variant="ghost" onClick={requestExit}><ChevronLeft size={19} />返回结果</Button>
        {session ? <Progress session={session} /> : <span>模拟面试</span>}
        {IS_MOCK_MODE && <span className="iv-mock">演示数据</span>}
      </div>

      <div className="iv-body">
        <InterviewerOrb state={orb} />
        <div className="iv-prompt fade-in" key={question?.id ?? session?.status}>
          <p className="iv-topic">
            {active ? question?.focus : complete ? job : "模拟面试"}
            {active && <span role="status">{status}</span>}
          </p>
          <h1 ref={heading} tabIndex={-1}>{active ? displayInterviewQuestion(question?.text) : complete ? "本次练习完成" : job}</h1>
        </div>
        {!session && <Welcome job={job} resumeId={resumeId} resumeName={resumeName} resumeStatus={resumeStatus} interview={interview} />}
        {active && (
          <>
            {rounds.length > 0 && (
              <Button variant="link" className="iv-recap" onClick={() => { speech.stop(); setDialog("review"); }}>
                <MessagesSquare size={17} />查看第 {rounds[rounds.length - 1].round} 轮反馈<ChevronRight size={16} />
              </Button>
            )}
            <AnswerEditor interview={interview} speech={speech} />
            <p className="iv-job">{job}</p>
          </>
        )}
        {complete && (
          <>
            <p className="iv-note">{resumeName} · 共 {rounds.length} 轮，以下内容整理自每轮反馈。</p>
            {!IS_MOCK_MODE && <Button onClick={() => onOpenGrowth(session.interview_id)}>查看深度复盘与成长中心</Button>}
            <InterviewReview rounds={rounds} reportState={reportState} checked={checked}
              onCheck={(key, value) => setChoices((current) => ({ ...current, [key]: value }))}
              onExit={exit} onRestart={() => { setChoices({}); interview.restart(); }} />
          </>
        )}
      </div>

      {dialog === "review" && <ReviewDialog rounds={rounds} onClose={() => setDialog(null)} />}
      {dialog === "exit" && (
        <Dialog title="返回匹配结果？" size="sm" onClose={() => setDialog(null)} footer={
          <>
            <Button variant="secondary" onClick={() => setDialog(null)}>继续面试</Button>
            <Button onClick={exit}>确认返回</Button>
          </>
        }>
          {pending ? "请求仍在处理中，离开后可能无法看到本次回复。" : "未提交的回答不会保留。"}
        </Dialog>
      )}
    </section>
  );
}
