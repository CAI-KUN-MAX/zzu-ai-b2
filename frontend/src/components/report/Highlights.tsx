import { CheckCircle2 } from "lucide-react";
import type { Highlight } from "../../types";

interface HighlightsProps {
  highlights: Highlight[];
  className?: string;
}

export function Highlights({ highlights = [], className = "mt-8" }: HighlightsProps) {
  return (
    <section className={className}>
      <h3 className="report-title">简历亮点</h3>
      {!highlights.length && <p className="report-note">本次未识别出明确亮点。</p>}
      {highlights.map((highlight, index) => (
        <div className="report-highlight" key={index}>
          <CheckCircle2 size={18} aria-hidden="true" />
          <div>
            <h4>{highlight.title}</h4>
            {highlight.evidence && (
              <blockquote>
                {highlight.source === "jd" ? "岗位原文" : highlight.source === "resume" ? "简历原文" : "原文依据"}
                <span aria-hidden="true"> · </span>{highlight.evidence}
              </blockquote>
            )}
          </div>
        </div>
      ))}
    </section>
  );
}
