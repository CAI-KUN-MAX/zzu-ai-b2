import { useEffect, useRef, useState } from "react";
import { answerPractice, compareReports, createPractice, downloadReport, generateReport, getOverview, getReport, listPractices, setDirection, setGoal } from "../api/growth";
import type { DeepReport, DimensionName, Overview, Practice, ReportState } from "../api/growth";

export const labels: Record<DimensionName, string> = { professional_knowledge: "专业知识", logical_thinking: "逻辑思维", communication: "表达能力", project_practice: "项目实践", problem_solving: "问题解决", job_fit: "岗位匹配" };
const keys = Object.keys(labels) as DimensionName[];
const directions = ["计算机 / 后端开发", "计算机 / 前端开发", "计算机 / 数据分析", "计算机 / 算法", "计算机 / 测试"];
const button = "growth-btn rounded-xl border border-surface-line px-3 py-2 text-sm min-h-11 hover:border-[var(--accent)] disabled:opacity-50";
const selectClass = "growth-select min-h-11 rounded-xl border border-surface-line px-3 py-2 text-sm";
function level(score: number | null) { return score === null ? "暂无法评估" : score >= 90 ? "优秀" : score >= 80 ? "良好" : score >= 70 ? "合格" : score >= 60 ? "有待加强" : "重点提升"; }

function Radar({ report, other }: { report: DeepReport; other?: DeepReport }) {
  const shape = (r: DeepReport) => keys.map((key, index) => {
    const angle = -Math.PI / 2 + index * Math.PI / 3;
    const value = r.dimensions[key].score;
    return value === null ? null : `${100 + Math.cos(angle) * value * .7},${90 + Math.sin(angle) * value * .7}`;
  });
  const points = shape(report); const otherPoints = other ? shape(other) : [];
  return <div><svg viewBox="0 0 200 180" role="img" aria-label="六维能力雷达图" className="mx-auto h-48 w-52">
    {[1, .5].map(scale => <polygon key={scale} points={keys.map((_, i) => `${100 + Math.cos(-Math.PI / 2 + i * Math.PI / 3) * 70 * scale},${90 + Math.sin(-Math.PI / 2 + i * Math.PI / 3) * 70 * scale}`).join(" ")} fill="none" stroke="#cbd5e1" />)}
    {points.every(Boolean) ? <polygon points={points.join(" ")} fill="#60a5fa55" stroke="#2563eb" /> : null}
    {other && otherPoints.every(Boolean) ? <polygon points={otherPoints.join(" ")} fill="#34d39933" stroke="#059669" /> : null}
  </svg>{points.some(point => !point) || (other && otherPoints.some(point => !point)) ? <p className="text-xs text-ink-500">部分维度无法评估，未绘制对应的完整雷达图。</p> : null}<p className="text-xs text-ink-500">蓝色：当前报告{other ? "；绿色：对比报告" : ""}。顺时针依次为专业知识、逻辑思维、表达能力、项目实践、问题解决、岗位匹配。</p></div>;
}

export function GrowthPage({ initialId }: { initialId?: string }) {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [overviewReady, setOverviewReady] = useState(false);
  const [selected, setSelected] = useState(initialId ?? "");
  const [state, setState] = useState<ReportState | null>(null);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  const [overviewRevision, setOverviewRevision] = useState(0);
  const [busy, setBusy] = useState(false);
  const [comparisonId, setComparisonId] = useState("");
  const [comparison, setComparison] = useState<Awaited<ReturnType<typeof compareReports>> | null>(null);
  const [practice, setPractice] = useState<Practice | null>(null);
  const [practices, setPractices] = useState<Practice[]>([]);
  const [answer, setAnswer] = useState("");
  const [dimension, setDimension] = useState<DimensionName>("professional_knowledge");
  const comparisonRequest = useRef(0);
  const stateOwner = useRef("");
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => { const controller = new AbortController(); setOverviewReady(false); getOverview(controller.signal).then(value => { setOverview(value); setOverviewReady(true); if (!initialId && !selected && value.latest_interview_id) setSelected(value.latest_interview_id); }).catch(e => { if (!controller.signal.aborted) { setError(e.message); setOverviewReady(true); } }); listPractices(controller.signal).then(x => setPractices(x.items)).catch(e => { if (!controller.signal.aborted) setError(e.message); }); return () => controller.abort(); }, [reload, overviewRevision]);
  useEffect(() => { comparisonRequest.current += 1; setComparison(null); return () => { comparisonRequest.current += 1; }; }, [selected, comparisonId]);
  useEffect(() => { setPractice(null); setAnswer(""); setComparisonId(""); }, [selected]);
  useEffect(() => {
    if (!selected) { setState(null); return; }
    const controller = new AbortController(); let timer: ReturnType<typeof setTimeout>;
    let refreshedOverview = false;
    if (stateOwner.current !== selected) { setState(null); stateOwner.current = selected; setError(""); }
    setRefreshing(true);
    const poll = () => getReport(selected, controller.signal).then(value => {
      if (controller.signal.aborted) return;
      if (value.interview_id !== selected) throw new Error("报告与所选面试不一致，请重新获取。");
      setError(""); setState(value); setRefreshing(false);
      if (value.status !== "running" && value.status !== "queued") clearTimeout(watchdog);
      if (value.status === "running" || value.status === "queued") timer = setTimeout(poll, 2500);
      else if (value.status === "succeeded" && !refreshedOverview) { refreshedOverview = true; setOverviewRevision(x => x + 1); }
    }).catch(e => { if (!controller.signal.aborted) { setRefreshing(false); setError(e.message); } });
    poll();
    const watchdog = setTimeout(() => {
      if (!controller.signal.aborted) {
        controller.abort();
        clearTimeout(timer);
        setRefreshing(false);
        setError("获取复盘超时，请重新加载或重试");
        setState(current => current && (current.status === "running" || current.status === "queued")
          ? { ...current, status: "failed", error: "复盘生成超时，请重试" }
          : current);
      }
    }, 200000);
    return () => { controller.abort(); clearTimeout(timer); clearTimeout(watchdog); };
  }, [selected, reload]);
  async function action(fn: () => Promise<unknown>, refresh = false) {
    setBusy(true); setError(""); try { await fn(); if (refresh) setReload(x => x + 1); } catch (e) { setError(e instanceof Error ? e.message : "操作失败，请重试"); } finally { setBusy(false); }
  }
  const report = stateOwner.current === selected ? state?.report : undefined;
  useEffect(() => {
    if (!report || practice) return;
    const goal = overview?.goal;
    if (goal && goal !== "auto" && keys.includes(goal as DimensionName)) {
      setDimension(goal as DimensionName);
      return;
    }
    const scored = keys.filter(key => report.dimensions[key].score !== null);
    if (scored.length) setDimension(scored.reduce((a, b) => (report.dimensions[a].score ?? 101) <= (report.dimensions[b].score ?? 101) ? a : b));
  }, [report, overview?.goal, practice]);
  const timeline = overview?.reports.filter(item => report && item.report.job_direction && directions.includes(item.report.job_direction) && item.report.job_direction === report.job_direction && item.report.version === report.version && keys.every(key => (item.report.dimensions[key].score === null) === (report.dimensions[key].score === null)) && item.report.overall_score !== null).slice().reverse() ?? [];
  const strengths = keys.filter(key => timeline.length >= 2 && timeline.slice(-2).every(item => (item.report.dimensions[key].score ?? -1) >= 80));
  const weaknesses = keys.filter(key => timeline.length >= 2 && timeline.slice(-2).every(item => item.report.dimensions[key].score !== null && (item.report.dimensions[key].score ?? 100) < 70));
  const improved = comparison?.comparable ? keys.filter(key => { const a = comparison.first.dimensions[key].score; const b = comparison.second.dimensions[key].score; return a !== null && b !== null && a < 70 && b >= 70; }) : [];
  const unresolved = comparison?.comparable ? keys.filter(key => { const a = comparison.first.dimensions[key].score; const b = comparison.second.dimensions[key].score; return a !== null && b !== null && a < 70 && b < 70; }) : [];
  return <div className="container-page activity-panel"><section className="dashboard-panel dashboard-wide space-y-5">
    <div><h1 className="text-xl font-semibold">我的成长中心</h1><p className="picker-hint">基于真实面试记录，关注每一次进步。</p></div>
    {error ? <p role="alert" className="text-sm text-rose-700">{error}</p> : null}
    {!overviewReady ? <p role="status">正在加载成长中心…</p> : <div className="grid gap-3 sm:grid-cols-3">
      <p className="growth-metric rounded-xl border border-surface-line p-4">已完成面试 <strong>{overview ? overview.interview_count : 0}</strong></p>
      <p className="growth-metric rounded-xl border border-surface-line p-4">深度报告 <strong>{overview ? overview.reports.length : 0}</strong></p>
      <p className="growth-metric rounded-xl border border-surface-line p-4">专项练习 <strong>{practices.length}</strong></p>
    </div>}
    {overviewReady && overview && <p className="text-sm">最近评分：{overview?.latest_score ?? "暂无法评估"}；较上次可比面试：{overview?.latest_change === null || overview?.latest_change === undefined ? "暂无可比记录" : `${overview.latest_change >= 0 ? "+" : ""}${overview.latest_change}`}</p>
    }
    <div className="flex flex-wrap gap-3 items-center"><label>成长目标 <select className={selectClass} value={overview?.goal ?? "auto"} onChange={e => void action(() => setGoal(e.target.value), true)}><option value="auto">系统推荐</option>{keys.map(key => <option key={key} value={key}>{labels[key]}</option>)}</select></label><span>阶段成就：{overview?.achievements.join("、") || "完成复盘后解锁"}</span></div>
    <div className="flex flex-wrap gap-2"><label>历史报告 <select className={selectClass} disabled={busy} value={selected} onChange={e => setSelected(e.target.value)}><option value="">请选择</option>{initialId && !overview?.reports.some(x => x.interview_id === initialId) ? <option value={initialId}>当前面试</option> : null}{overview?.reports.map(item => <option key={item.interview_id} value={item.interview_id}>{item.title} · {new Date(item.created_at).toLocaleDateString()}</option>)}</select></label></div>
    {overviewReady && !selected ? <div className="rounded-xl border border-dashed border-surface-line p-5"><p className="picker-hint">完成一场模拟面试后，这里会统计次数并生成深度复盘。</p><p className="picker-hint">还没有可查看的报告时，先从匹配结果开始练习。</p><p><a className="ui-primary inline-flex min-h-11 items-center rounded-xl px-4" href="#interview">去开始练习</a>{overview?.latest_interview_id ? <button className={button} disabled={busy} onClick={() => { setSelected(overview.latest_interview_id!); void action(() => generateReport(overview.latest_interview_id!), true); }}>生成深度复盘</button> : null}</p></div> : null}
    {selected && state?.status === "not_started" ? <button className={button} disabled={busy} onClick={() => void action(() => generateReport(selected), true)}>生成深度复盘</button> : null}
    {state?.status === "running" || state?.status === "queued" ? <p role="status">深度复盘正在生成，基础面试反馈仍可在历史记录中查看。</p> : null}
    {state?.status === "failed" ? <p role="alert">{state.error} <button className={button} disabled={busy} onClick={() => void action(() => generateReport(selected), true)}>重试</button></p> : null}
    {refreshing && report ? <p role="status" className="picker-hint">报告正在更新，当前内容仍可查看。</p> : null}
    {report ? <>
      <div className="flex flex-wrap items-center gap-3"><h2 className="text-lg font-semibold">面试深度复盘</h2><button type="button" className={button} onClick={() => document.getElementById("growth-practice")?.scrollIntoView({ block: "start", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" })}>去专项练习</button><button className={button} onClick={() => void action(() => downloadReport(selected))}>下载 PDF</button><label>岗位方向 <select className={selectClass} value={report.job_direction ?? ""} onChange={e => { const direction = e.target.value || null; void action(async () => { await setDirection(selected, direction); setComparison(null); }, true); }}><option value="">未分类</option>{report.job_direction && !directions.includes(report.job_direction) ? <option value={report.job_direction}>{report.job_direction}（历史分类，不可比较）</option> : null}{directions.map(direction => <option key={direction}>{direction}</option>)}</select></label></div>
      <div className="grid gap-4 md:grid-cols-2"><div><h3 className="font-semibold">综合评分：{report.overall_score ?? "暂无法评估"} · {level(report.overall_score)}</h3><p className="text-sm">{report.summary}</p>{report.advice[0] ? <p className="picker-hint">下一步：{report.advice[0]}</p> : null}<Radar report={report} other={comparison?.comparable ? comparison.second : undefined} /></div><div>{keys.map(key => <div key={key} className="mb-2 text-sm"><strong>{labels[key]}：{report.dimensions[key].score ?? "暂无法评估"}</strong><p>{report.dimensions[key].reason}</p>{report.dimensions[key].evidence.map((e, i) => <p key={i} className="text-xs text-ink-500">第 {e.round} 题：{e.quote}</p>)}</div>)}</div></div>
      <div className="grid gap-3 sm:grid-cols-2">{([["优势", report.strengths], ["短板", report.weaknesses], ["重点改进", report.priorities], ["成长建议", report.advice]] as const).map(([title, items]) => <div key={title}><h3 className="font-semibold">{title}</h3><ul className="list-disc pl-5 text-sm">{items.map((item, i) => <li key={i}>{item}</li>)}</ul></div>)}</div>
      <section><h3 className="font-semibold">成长趋势</h3>{timeline.length < 2 ? <p className="picker-hint">需要至少两份同方向、同评分版本且有效维度一致的报告。</p> : <svg viewBox="0 0 300 120" className="h-32 w-full max-w-lg" role="img" aria-label="可比面试综合分趋势"><polyline fill="none" stroke="#2563eb" strokeWidth="2" points={timeline.map((item, i) => `${20 + i * 260 / (timeline.length - 1)},${110 - (item.report.overall_score ?? 0)}`).join(" ")} />{timeline.map((item, i) => <circle key={item.interview_id} cx={20 + i * 260 / (timeline.length - 1)} cy={110 - (item.report.overall_score ?? 0)} r="3" fill="#2563eb"><title>{item.report.overall_score}</title></circle>)}</svg>}</section>
      {timeline.length >= 2 ? <p className="text-xs text-ink-500">{timeline.map(item => `${new Date(item.created_at).toLocaleDateString()}：${item.report.overall_score}`).join(" · ")}</p> : null}
      {timeline.length >= 2 ? <p className="text-sm">最近两次持续优势：{strengths.map(key => labels[key]).join("、") || "暂无"}；持续待提升：{weaknesses.map(key => labels[key]).join("、") || "暂无"}。</p> : null}
      <div className="flex flex-wrap gap-2"><select aria-label="选择对比报告" disabled={busy} className={button} value={comparisonId} onChange={e => setComparisonId(e.target.value)}><option value="">选择对比报告</option>{overview?.reports.filter(item => item.interview_id !== selected).map(item => <option key={item.interview_id} value={item.interview_id}>{item.title} · {new Date(item.created_at).toLocaleDateString()}</option>)}</select><button className={button} disabled={!comparisonId || busy} onClick={() => void action(async () => { const requestId = ++comparisonRequest.current; const result = await compareReports(selected, comparisonId); if (requestId === comparisonRequest.current) setComparison(result); })}>对比</button></div>
      {comparison ? <p className="text-sm">{comparison.comparable ? `综合分变化：${comparison.overall_change === null ? "暂无法评估" : comparison.overall_change}` : "两份报告不可直接比较分数，可并排查看。"}</p> : null}
      {comparison ? <><div className="grid gap-2 sm:grid-cols-2"><p>{comparison.first.summary}</p><p>{comparison.second.summary}</p></div>{!comparison.comparable ? <Radar report={comparison.second} /> : null}<div className="grid gap-2 sm:grid-cols-2">{keys.map(key => { const first = comparison.first.dimensions[key].score; const second = comparison.second.dimensions[key].score; return <p key={key} className="text-sm">{labels[key]}：{first ?? "未评估"} → {second ?? "未评估"}{comparison.comparable && first !== null && second !== null ? `（${second - first >= 0 ? "+" : ""}${second - first}）` : ""}</p>; })}</div><p className="text-sm">本次待提升：{comparison.first.weaknesses.join("；")}；对比报告待提升：{comparison.second.weaknesses.join("；")}</p>{comparison.comparable ? <p className="text-sm">按维度评分，原薄弱项中已提升至合格：{improved.map(key => labels[key]).join("、") || "暂无"}；仍待提升：{unresolved.map(key => labels[key]).join("、") || "暂无"}。具体问题需结合原文判断。</p> : null}<p className="text-sm">两份报告重复提及：{comparison.first.weaknesses.filter(item => comparison.second.weaknesses.includes(item)).join("；") || "没有完全相同的表述"}。</p><p className="text-sm">下一步建议：{comparison.second.advice.join("；")}</p></> : null}
      <section><h3 className="font-semibold">逐题复盘</h3>{report.rounds.map(item => <details key={item.round} className="mt-2 rounded-xl border border-surface-line p-3"><summary>第 {item.round} 题：{item.question}</summary>{([["原始回答", item.answer], ["问题分析", item.analysis], ["优化示范", item.example], ["优化理由", item.rationale]] as const).map(([title, text]) => <p key={title} className="mt-2 whitespace-pre-wrap text-sm"><strong>{title}：</strong>{text}</p>)}</details>)}</section>
      <section id="growth-practice" className="space-y-3"><h3 className="font-semibold">专项强化练习</h3><select aria-label="选择练习能力" className={button} value={dimension} onChange={e => setDimension(e.target.value as DimensionName)}>{keys.map(key => <option key={key} value={key}>{labels[key]}</option>)}</select> <button className={button} disabled={busy} onClick={() => void action(async () => { setPractice(await createPractice(selected, dimension)); setAnswer(""); })}>生成练习题</button>
        {practice ? <div className="space-y-2"><p className="picker-hint">当前题目能力：{labels[practice.dimension]}；上方选择用于生成下一题。</p><p>{practice.question}</p>{practice.feedback ? <><p>{practice.feedback.feedback}</p><ul className="list-disc pl-5">{practice.feedback.improvements.map((x, i) => <li key={i}>{x}</li>)}</ul></> : <><textarea aria-label="专项练习回答" className="w-full rounded-lg border p-3" rows={4} value={answer} onChange={e => setAnswer(e.target.value)} placeholder="输入至少 20 字的回答" /><button className={button} disabled={busy || answer.trim().length < 20} onClick={() => void action(async () => { setPractice(await answerPractice(practice.id, answer)); setReload(x => x + 1); })}>提交并获取反馈</button></>}</div> : null}
        <details><summary>练习记录（{practices.length}）</summary>{practices.map(item => <div key={item.id} className="mt-2 text-sm"><strong>{item.question}</strong><p>{new Date(item.created_at).toLocaleString()}</p><p>{item.answer}</p><p>{item.feedback?.feedback}</p>{item.feedback?.improvements.map((text, i) => <p key={i}>{text}</p>)}</div>)}</details>
      </section>
    </> : null}
  </section></div>;
}
