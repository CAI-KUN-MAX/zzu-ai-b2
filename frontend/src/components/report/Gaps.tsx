import { ChevronDown } from "lucide-react";
import type { Gap } from "../../types";
import { severityMeta } from "../../lib/theme";

interface GapsProps {
  gaps: Gap[];
  className?: string;
}

export function Gaps({ gaps = [], className = "mt-10" }: GapsProps) {
  return (
    <section className={className}>
      <h3 className="report-title">能力缺口与改进建议</h3>
      {!gaps.length && <p className="report-note">本次未识别出明显缺口。</p>}
      {gaps.map((gap, index) => (
        <details className="report-fold report-gap" key={index} open={index === 0}>
          <summary>
            <span>{gap.title}</span>
            <small data-severity={gap.severity}>{severityMeta(gap.severity).label}</small>
            <ChevronDown size={18} aria-hidden="true" />
          </summary>
          <dl className="report-evidence">
            <dt>岗位要求</dt>
            <dd>{gap.jd_requirement || "未提供"}</dd>
            <dt>简历现状</dt>
            <dd>{gap.resume_evidence || "在已提取的内容中未找到依据"}</dd>
            {gap.suggestion?.trim() && (
              <>
                <dt className="report-action-label">改进建议</dt>
                <dd>{gap.suggestion}</dd>
              </>
            )}
          </dl>
        </details>
      ))}
    </section>
  );
}
