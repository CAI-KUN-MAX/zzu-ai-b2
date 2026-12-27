import type { DimensionScore } from "../../types";

interface DimensionBarsProps {
  dimensions: DimensionScore[];
  title?: string;
  hint?: string;
  className?: string;
}

/** 显示接口原值，只有进度条的绘制范围会限制在 0–100。 */
export function DimensionBars({
  dimensions = [],
  title = "维度得分",
  hint,
  className = "mt-6",
}: DimensionBarsProps) {
  return (
    <section className={`report-bars ${className}`} aria-label={title}>
      <h3 className="report-title">{title}</h3>
      {hint && <p className="report-note">{hint}</p>}
      {!dimensions.length && <p className="report-note">本次未返回维度明细。</p>}
      {dimensions.map(({ key, label, weight, score }) => (
        <div className="report-dimension" key={key}>
          <span>{label}</span>
          {Number.isFinite(weight) && <small>权重 {Math.round(weight * 100)}%</small>}
          {Number.isFinite(score) && (
            <span className="report-track" aria-hidden="true">
              <span style={{ transform: `scaleX(${Math.max(0, Math.min(100, score)) / 100})` }} />
            </span>
          )}
          <strong>{Number.isFinite(score) ? score : "—"}</strong>
        </div>
      ))}
    </section>
  );
}
