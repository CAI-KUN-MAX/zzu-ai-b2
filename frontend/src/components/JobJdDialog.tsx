import { ArrowUpRight, Check, Minus } from "lucide-react";
import { IS_MOCK_MODE } from "../api/http";
import type { Job } from "../types";
import { Button, Dialog } from "./ui";
import "../styles/job-facts.css";

interface JobJdDialogProps {
  job: Job;
  selected: boolean;
  disabled?: boolean;
  onToggle: () => void;
  onClose: () => void;
}

// 只按招聘正文自带的小标题分段。保留前言、原有顺序和未知格式的全文。
function JobDescription({ text }: { text: string }) {
  const parts = text.split(/(岗位职责|工作职责|任职要求|岗位要求|职位描述|职位要求)[：:]/);
  return parts.map((part, index) => {
    if (index % 2) return <h3 key={index}>{part}</h3>;
    const body = part.trim().replace(/([。；])\s*(?=\d{1,2}[.、])/g, "$1\n");
    return body ? <p key={index}>{body}</p> : null;
  });
}

export function JobFacts({ job }: { job: Job }) {
  const facts = [
    ["公司", job.company],
    ["城市", job.cities.join(" / ")],
    ["学历", job.education_requirement || job.education],
    ["专业", job.majors?.join("、") || "不限"],
    ["届别", job.graduation_year || "未注明"],
    ["发布日期", job.published_at],
  ];
  const url = job.application_url || job.source_url;
  return (
    <div className="job-facts">
      <dl>
        {facts.map(([label, value]) => (
          <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
        ))}
      </dl>
      <JobDescription text={job.jd_text} />
      <div className="job-source">
        {IS_MOCK_MODE ? (
          <span>演示岗位，招聘信息与投递地址仅作示例。</span>
        ) : (
          <>
            {url && /^https?:\/\//i.test(url) && (
              <a href={url} target="_blank" rel="noopener noreferrer">
                查看招聘来源 <ArrowUpRight size={15} />
              </a>
            )}
            <span>核验日期 {job.verified_at?.slice(0, 10) || "未提供"}，最新信息以招聘方为准。</span>
            {job.verification_note && <span>{job.verification_note}</span>}
          </>
        )}
        {job.application_status !== "open" && !(job.verification_note || "").includes(job.application_status === "closed" ? "招聘已结束" : "投递状态待核验") && (
          <strong>{job.application_status === "closed" ? "招聘已结束。" : "投递状态待核验，仅供匹配参考。"}</strong>
        )}
      </div>
    </div>
  );
}

export function JobJdDialog({ job, selected, disabled, onToggle, onClose }: JobJdDialogProps) {
  return (
    <Dialog
      title={job.title}
      onClose={onClose}
      footer={
        <div className="job-dialog-actions">
          <span>{job.category}</span>
          <Button
            disabled={disabled}
            variant={selected ? "secondary" : "primary"}
            onClick={() => { onToggle(); onClose(); }}
          >
            {selected ? <Minus size={18} /> : <Check size={18} />}
            {disabled ? "已达选择上限" : selected ? "取消选择" : "选择这个岗位"}
          </Button>
        </div>
      }
    >
      <JobFacts job={job} />
    </Dialog>
  );
}
