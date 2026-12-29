import { useEffect, useRef, useState } from "react";
import { ApiError, IS_MOCK_MODE } from "../../api/http";
import {
  ANSWER_MAX, ANSWER_MIN, answerLength, createInterview, finishInterview, getInterviewReport,
  isSessionExpired, recoverInterview, submitAnswer,
} from "../../api/interviews";
import { getStorageScope } from "../../lib/jobMatchStorage";
import type {
  InterviewReport, InterviewSession, InterviewTurn,
} from "../../types";

export type Round = InterviewTurn & { round: number };
type Pending = "recover" | "create" | "submit" | null;
type Failure = { message: string; expired?: boolean; conflict?: boolean; recoverable?: boolean };

// Keep the identifier in the current tab. The legacy record can still be recovered
// if both the resume and JD match. The server checks ownership on every request.
const LEGACY_KEY = "offer-interview-session";
function storageKey() {
  return [LEGACY_KEY, getStorageScope(), IS_MOCK_MODE ? "mock" : "api"].join(":");
}

function savedSession(key: string, resumeId: string, jdText: string): string | null {
  try {
    const raw = sessionStorage.getItem(key) ?? (!IS_MOCK_MODE && sessionStorage.getItem(LEGACY_KEY));
    const value = raw ? JSON.parse(raw) : null;
    if (value?.resumeId === resumeId && value.jdText === jdText && typeof value.id === "string") {
      return value.id;
    }
  } catch { /* Storage is optional. */ }
  return null;
}

function saveSession(key: string, resumeId: string, jdText: string, id: string | null) {
  try {
    if (id) sessionStorage.setItem(key, JSON.stringify({ id, resumeId, jdText }));
    else sessionStorage.removeItem(key);
    if (!IS_MOCK_MODE && savedSession(LEGACY_KEY, resumeId, jdText)) {
      sessionStorage.removeItem(LEGACY_KEY);
    }
  } catch { /* The current session still works without storage. */ }
}

function validateSession(session: InterviewSession) {
  if (!session.interview_id || !Number.isInteger(session.max_rounds) ||
      !Number.isInteger(session.round) || session.round < 1 || session.round > session.max_rounds ||
      (session.status === "active" && (!session.question?.id || !session.question.text))) {
    throw new ApiError("面试信息不完整，请重试。");
  }
}

export function useInterview(resumeId: string, jdText: string) {
  const [key] = useState(storageKey);
  const [restoreId] = useState(() => savedSession(key, resumeId, jdText));
  const [retry, setRetry] = useState(0);
  const [session, setSession] = useState<InterviewSession | null>(null);
  const [rounds, setRounds] = useState<Round[]>([]);
  const [answer, setAnswer] = useState("");
  const [pending, setPending] = useState<Pending>(restoreId ? "recover" : null);
  const [failure, setFailure] = useState<Failure | null>(null);
  // A ref guards synchronous double clicks before React flushes the disabled state.
  const inFlight = useRef(false);
  const mounted = useRef(false);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  useEffect(() => {
    if (!restoreId) return;
    let cancelled = false;
    setPending("recover");
    setFailure(null);
    recoverInterview(restoreId).then((result) => {
      if (cancelled) return;
      validateSession(result);
      if (result.interview_id !== restoreId) throw new ApiError("面试记录不匹配，请重新打开岗位。");
      setRounds(result.turns.map((turn, index) => ({ ...turn, round: index + 1 })));
      setSession(result);
      saveSession(key, resumeId, jdText, restoreId);
    }).catch((error: unknown) => {
      if (cancelled) return;
      if (isSessionExpired(error)) saveSession(key, resumeId, jdText, null);
      setFailure({
        message: error instanceof ApiError ? error.message : "恢复面试失败，请重试。",
        recoverable: !isSessionExpired(error),
      });
    }).finally(() => { if (!cancelled) setPending(null); });
    return () => { cancelled = true; };
  }, [restoreId, retry, key, resumeId, jdText]);

  async function start() {
    if (inFlight.current || pending) return;
    inFlight.current = true;
    setPending("create");
    setFailure(null);
    try {
      const value = await createInterview(resumeId, jdText);
      if (!mounted.current) return;
      validateSession(value);
      saveSession(key, resumeId, jdText, value.interview_id);
      setSession(value);
    } catch (error) {
      const unavailable = error instanceof ApiError && error.status === 404 && (!error.code || error.code === "HTTP_ERROR");
      setFailure({ message: unavailable ? "面试服务暂未就绪，请稍后再试。"
        : error instanceof ApiError ? error.message : "创建面试失败，请稍后重试。" });
    } finally {
      inFlight.current = false;
      setPending(null);
    }
  }

  const words = answerLength(answer);
  const canSubmit = !!session?.question && !pending && !failure?.expired && words >= ANSWER_MIN && words <= ANSWER_MAX;

  async function submit() {
    if (!session?.question || !canSubmit || inFlight.current) return;
    inFlight.current = true;
    setPending("submit");
    setFailure(null);
    const text = answer.trim();
    const { question, interview_id } = session;
    try {
      const result = await submitAnswer(interview_id, question.id, text);
      if (!mounted.current) return;
      const retrySame = result.next_question?.id === question.id;
      const next: InterviewSession = {
        interview_id,
        status: result.status,
        // The answer response reports the round just finished, not the next one.
        round: result.round + (result.status === "active" ? 1 : 0),
        max_rounds: result.max_rounds,
        question: result.next_question,
      };
      validateSession(next);
      if (result.interview_id !== interview_id || result.round !== session.round || !result.feedback) {
        throw new ApiError("本轮反馈不完整，请重试。");
      }
      if (retrySame || !["active", "completed"].includes(result.status) ||
          (result.status === "completed") !== (result.round === session.max_rounds)) {
        throw new ApiError("未确认本轮已保存，请重试。");
      }
      const round = { off_topic: result.off_topic, round: result.round, answer: text, feedback: result.feedback, question };
      setRounds((previous) => [...previous, round]);
      setAnswer("");
      setSession(next);
    } catch (error) {
      // A lost response can be replayed with the original text, even after 409.
      setFailure({
        message: error instanceof ApiError ? error.message : "提交失败，请稍后重试。",
        expired: isSessionExpired(error),
        conflict: error instanceof ApiError && error.status === 409 && /已回答|已完成|轮次不符/.test(error.message),
      });
    } finally {
      inFlight.current = false;
      setPending(null);
    }
  }

  async function finish() {
    if (!session || pending || inFlight.current || !rounds.length) return;
    inFlight.current = true;
    setPending("submit");
    try {
      const saved = await finishInterview(session.interview_id);
      validateSession(saved);
      if (saved.interview_id !== session.interview_id || saved.status !== "ended") throw new Error();
      setRounds(saved.turns.map((turn, index) => ({ ...turn, round: index + 1 })));
      setSession(saved);
      setAnswer("");
      setFailure(null);
    } catch {
      setFailure({ message: "提前结束未确认，请保留回答并重试。" });
    } finally {
      inFlight.current = false;
      setPending(null);
    }
  }

  function restart() {
    saveSession(key, resumeId, jdText, null);
    setFailure(null);
    setAnswer("");
    setSession(null);
    setRounds([]);
  }

  return {
    session, rounds, answer, setAnswer, words, canSubmit, pending, failure,
    start, submit, finish, restart, recover: () => setRetry((value) => value + 1),
  };
}

export function useReport(id?: string) {
  const [report, setReport] = useState<InterviewReport>();
  const [error, setError] = useState<string>();
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (IS_MOCK_MODE || !id) { setReport(undefined); setError(undefined); return; }
    let cancelled = false;
    setError(undefined);
    getInterviewReport(id).then((value) => {
      if (!cancelled) setReport(value);
    }).catch((err: unknown) => {
      if (!cancelled) setError(err instanceof ApiError ? err.message : "报告加载失败，请重试。");
    });
    return () => { cancelled = true; };
  }, [id, attempt]);
  return { report, error, reload: () => setAttempt((value) => value + 1) };
}

export type InterviewController = ReturnType<typeof useInterview>;
