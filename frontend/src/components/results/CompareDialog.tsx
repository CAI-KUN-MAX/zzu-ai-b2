import { Fragment, useState, type ReactNode } from "react";
import type { DimensionScore, Job, JobMatchItem } from "../../types";
import { Button, Dialog, ProgressRing } from "../ui";
import { analysisLabel } from "./analysis";

interface CompareDialogProps {
  items: JobMatchItem[];
  selected: JobMatchItem;
  jobs: Record<string, Job>;
  onChoose: (id: string) => void;
  onClose: () => void;
}

interface Row {
  label: string;
  value: (item: JobMatchItem) => ReactNode;
}

function dimensionsOf(left: JobMatchItem, right: JobMatchItem, get: (item: JobMatchItem) => DimensionScore[]): Row[] {
  const labels = new Map([...get(left), ...get(right)].map(({ key, label }) => [key, label]));
  return Array.from(labels, ([key, label]) => ({
    label,
    value: item => get(item).find(d => d.key === key)?.score ?? "—",
  }));
}

export function CompareDialog({ items, selected, jobs, onChoose, onClose }: CompareDialogProps) {
  const [ids, setIds] = useState([selected.job_id, items.find(item => item !== selected)?.job_id]);
  // 按岗位 ID 跟踪两列，深度诊断更新分数和名次时不会换岗。
  const left = items.find(item => item.job_id === ids[0]) ?? selected;
  const right = items.find(item => item.job_id === ids[1] && item !== left) ?? items.find(item => item !== left);
  if (!right) return null;
  const pair = [left, right];
  const rules = dimensionsOf(left, right, item => item.subscores ?? []);
  const diagnostic = dimensionsOf(left, right, item => item.report?.dimension_scores ?? []);
  const groups: Array<{ title: string; rows: Row[] }> = [
    {
      title: "匹配分析",
      rows: [
        { label: "分析状态", value: analysisLabel },
        { label: "匹配理由", value: item => item.reason || "—" },
        { label: "已命中", value: item => item.matched?.join("、") || "—" },
        { label: "未命中", value: item => item.missing?.join("、") || "—" },
      ],
    },
    ...(rules.length ? [{ title: "规则分项", rows: rules }] : []),
    ...(diagnostic.length ? [{ title: "诊断分项", rows: diagnostic }] : []),
  ];

  return (
    <Dialog title="岗位对比" size="lg" className="match-compare" onClose={onClose}>
      <table>
        <thead>
          <tr>
            {pair.map((item, index) => (
              <th scope="col" key={index}>
                <select
                  aria-label={index ? "右侧岗位" : "左侧岗位"}
                  value={item.job_id}
                  onChange={event => {
                    const next = pair.map(job => job.job_id);
                    next[index] = event.target.value;
                    setIds(next);
                  }}
                >
                  {items.map((option, rank) => (
                    <option key={option.job_id} value={option.job_id} disabled={pair[1 - index] === option}>
                      {rank + 1}. {option.title} · {jobs[option.job_id]?.company || "企业未提供"}
                    </option>
                  ))}
                </select>
                <strong>{item.title}</strong>
                <span>{[jobs[item.job_id]?.company, jobs[item.job_id]?.cities?.join(" / ")].filter(Boolean).join(" · ")}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          <tr>
            {pair.map(item => (
              <td key={item.job_id}>
                <div className="match-compare-score" data-level={item.level}>
                  <ProgressRing size={80} value={item.score} color="var(--match-color)" label="匹配分" />
                  {item.level_label}
                </div>
                <Button
                  variant="link" size="sm"
                  aria-label={`查看匹配 · ${item.title} · ${jobs[item.job_id]?.company ?? ""}`}
                  onClick={() => onChoose(item.job_id)}
                >
                  查看匹配
                </Button>
              </td>
            ))}
          </tr>
        </tbody>
        {groups.map(group => (
          <tbody key={group.title}>
            <tr><th colSpan={2} scope="rowgroup">{group.title}</th></tr>
            {group.rows.map((row, index) => (
              <Fragment key={index}>
                <tr><th colSpan={2}>{row.label}</th></tr>
                <tr>{pair.map(item => <td key={item.job_id}>{row.value(item)}</td>)}</tr>
              </Fragment>
            ))}
          </tbody>
        ))}
      </table>
      <p className="report-note">“—” 表示该岗位没有对应数据。</p>
    </Dialog>
  );
}
