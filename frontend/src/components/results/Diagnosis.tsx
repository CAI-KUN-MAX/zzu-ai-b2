import { ChevronDown, FileSearch } from "lucide-react";
import type { JobMatchItem } from "../../types";
import { DimensionBars } from "../report/DimensionBars";
import { Highlights } from "../report/Highlights";
import { Gaps } from "../report/Gaps";
import { RewriteSuggestions } from "../report/RewriteSuggestions";
import { EmptyState, Skeleton } from "../ui";
import { isAnalyzing, isSample, noReportReason } from "./analysis";

export function Diagnosis({ item }: { item: JobMatchItem }) {
  const report = item.report;
  if (!report) {
    if (isAnalyzing(item)) {
      return (
        <div role="status" className="match-loading">
          <p>正在生成简历诊断，完成后将自动显示。</p>
          <Skeleton /><Skeleton />
        </div>
      );
    }
    return (
      <EmptyState
        title="仅有基础评分"
        description={noReportReason(item)}
        icon={<FileSearch size={32} aria-hidden="true" />}
      />
    );
  }

  const sample = isSample(item);
  return (
    <article className="match-diagnosis" aria-label="简历诊断报告">
      <header>
        <div className="report-note">{sample ? "模拟诊断" : "AI 诊断"} · {report.overall_score} 分</div>
        <p>{report.summary}</p>
      </header>
      <Highlights highlights={report.highlights ?? []} className="" />
      <Gaps gaps={report.gaps ?? []} className="" />
      <RewriteSuggestions gaps={report.gaps ?? []} className="" />
      <details className="report-fold">
        <summary>诊断分项<ChevronDown size={18} aria-hidden="true" /></summary>
        <DimensionBars dimensions={report.dimension_scores ?? []} className="" />
      </details>
      <footer className="report-note">
        {sample ? "模拟报告" : report.meta?.model && `由 ${report.meta.model} 生成`}
        {Number.isFinite(report.meta?.elapsed_ms) && ` · 耗时 ${(report.meta.elapsed_ms / 1000).toFixed(1)} 秒`}
        <p>{report.disclaimer || "诊断与建议仅供参考，请以招聘要求为准。"}</p>
      </footer>
    </article>
  );
}
