import { useState } from "react";
import { Check, CheckCircle2, ChevronDown, Lightbulb, ListChecks } from "lucide-react";
import { IS_MOCK_MODE } from "../../api/http";
import { Button, Dialog, Skeleton } from "../ui";
import type { Round, useReport } from "./useInterview";
import { displayInterviewQuestion } from "../ResumeParseViewer";

const GROUPS = [
  { field: "strengths", name: "做得好", Icon: CheckCircle2 },
  { field: "improvements", name: "可以补充", Icon: Lightbulb },
  { field: "reference_points", name: "参考要点", Icon: ListChecks },
] as const;

function RoundReview({ record, expanded }: { record: Round; expanded?: boolean }) {
  return (
    <details className="iv-details" open={expanded}>
      <summary>
        <span>第 {record.round} 轮</span>
        <strong>{record.question.focus}</strong>
        <ChevronDown size={18} />
      </summary>
      <div className="iv-detail-body fade-in">
        <h3>{displayInterviewQuestion(record.question.text)}</h3>
        <p className="iv-response">{record.answer}</p>
        {GROUPS.map(({ field, name, Icon }) => {
          const entries = record.feedback[field];
          if (!entries.length) return null;
          return (
            <section key={field} data-field={field}>
              <h4><Icon size={17} />{name}</h4>
              <ul>{entries.map((item, index) => <li key={index}>{item}</li>)}</ul>
            </section>
          );
        })}
      </div>
    </details>
  );
}

export function ReviewDialog({ rounds, onClose }: { rounds: Round[]; onClose: () => void }) {
  return (
    <Dialog title="回答与反馈" onClose={onClose} className="iv-review">
      {rounds.slice().reverse().map((round, index) => (
        <RoundReview key={round.round} record={round} expanded={index === 0} />
      ))}
    </Dialog>
  );
}

interface ReviewProps {
  rounds: Round[];
  reportState: ReturnType<typeof useReport>;
  checked: Record<string, boolean>;
  onCheck: (key: string, checked: boolean) => void;
  onExit: () => void;
  onRestart: () => void;
}

function ResumeNotes({ reportState, checked, onCheck }: Pick<ReviewProps, "reportState" | "checked" | "onCheck">) {
  const { report, error, reload } = reportState;
  if (IS_MOCK_MODE) return null;
  if (error) return (
    <div role="alert" className="iv-error">
      {error} <Button variant="link" size="sm" onClick={reload}>重新加载报告</Button>
    </div>
  );
  if (!report) return (
    <div role="status" className="iv-report">
      正在加载面试报告…
      <Skeleton style={{ height: 48 }} />
    </div>
  );

  return (
    <section className="iv-report">
      <h2>简历核对提示</h2>
      <p>{report.confirmation_notice}</p>
      <p>只勾选适合岗位且符合真实经历的提示。返回后可在当前标签页查看，简历原件不会改动。</p>
      <details className="iv-details">
        <summary><strong>查看本次面试的岗位要求</strong><ChevronDown size={18} /></summary>
        <p className="iv-response">{report.jd_text}</p>
      </details>
      {report.rounds.map(({ round, resume_suggestions }) => resume_suggestions.length > 0 && (
        <fieldset key={round}>
          <legend>第 {round} 轮</legend>
          {resume_suggestions.map((suggestion, index) => {
            const key = `${round}-${index}`;
            return (
              <label key={key}>
                <input type="checkbox" checked={!!checked[key]} onChange={(event) => onCheck(key, event.target.checked)} />
                <span>{suggestion}</span>
              </label>
            );
          })}
        </fieldset>
      ))}
    </section>
  );
}

export function InterviewReview({ rounds, onExit, onRestart, ...notes }: ReviewProps) {
  const [field, setField] = useState<"strengths" | "improvements">("strengths");
  const entries = rounds.filter((record) => record.feedback[field].length);
  return (
    <div className="iv-review iv-summary fade-in">
      <section aria-label="面试反馈汇总">
        <div className="iv-summary-tabs">
          <Button size="sm" variant={field === "strengths" ? "secondary" : "ghost"}
            aria-pressed={field === "strengths"} onClick={() => setField("strengths")}>表现亮点</Button>
          <Button size="sm" variant={field === "improvements" ? "secondary" : "ghost"}
            aria-pressed={field === "improvements"} onClick={() => setField("improvements")}>后续练习</Button>
        </div>
        <div key={field} className="iv-insights fade-in">
          {entries.length ? entries.map((record) => (
            <div key={record.round}>
              <h3>第 {record.round} 轮</h3>
              <ul>{record.feedback[field].map((item, index) => (
                <li key={index}>
                  {field === "strengths" ? <Check size={17} /> : <Lightbulb size={17} />}
                  <span>{item}</span>
                </li>
              ))}</ul>
            </div>
          )) : <p className="muted">本次没有相关反馈。</p>}
        </div>
      </section>
      <ResumeNotes {...notes} />
      <section>
        <h2>逐轮回顾</h2>
        {rounds.map((record) => <RoundReview key={record.round} record={record} />)}
      </section>
      <div className="iv-actions">
        <Button variant="secondary" onClick={onRestart}>再练一遍</Button>
        <Button onClick={onExit}>返回结果页</Button>
      </div>
    </div>
  );
}
