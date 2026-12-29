import { useState } from "react";
import { Copy } from "lucide-react";
import type { Gap } from "../../types";
import { Button, useToast } from "../ui";

interface RewriteSuggestionsProps {
  gaps: Gap[];
  className?: string;
}

async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const focus = document.activeElement;
    const holder = document.createElement("textarea");
    holder.value = text;
    holder.style.position = "fixed";
    holder.style.opacity = "0";
    document.body.appendChild(holder);
    try {
      holder.select();
      return document.execCommand("copy");
    } catch {
      return false;
    } finally {
      holder.remove();
      if (focus instanceof HTMLElement) focus.focus({ preventScroll: true });
    }
  }
}

export function RewriteSuggestions({ gaps = [], className = "mt-10" }: RewriteSuggestionsProps) {
  const items = gaps.filter(gap => gap.rewrite_suggestion?.trim() &&
    !/【[^】]+】|待补充|若确有相关经历/.test(gap.rewrite_suggestion));
  const [failed, setFailed] = useState<number | null>(null);
  const toast = useToast();
  if (!items.length && !gaps.length) return null;

  async function copySuggestion(text: string, index: number) {
    const copied = await copyText(text);
    setFailed(copied ? null : index);
    if (copied) toast("已复制改写建议");
  }

  return (
    <section className={className}>
      <h3 className="report-title">简历改写建议</h3>
      <p className="report-note">{items.length < gaps.length ? "部分经历缺少依据，请补充项目名称、本人负责的任务、具体操作及可核实的结果。" : "复制前请核对项目经历和数据。"}</p>
      {items.map((gap, index) => (
        <article className="report-rewrite" key={index}>
          <h4>{gap.title}</h4>
          <blockquote>{gap.resume_evidence || "简历中尚未体现，请核实后使用。"}</blockquote>
          <p>{gap.rewrite_suggestion}</p>
          <Button
            variant="link"
            size="sm"
            onClick={() => void copySuggestion(gap.rewrite_suggestion ?? "", index)}
            aria-label={`复制“${gap.title}”的改写建议`}
          >
            <Copy size={15} aria-hidden="true" />复制建议
          </Button>
          {failed === index && <p className="match-error" role="alert">复制失败，请选中文字手动复制。</p>}
        </article>
      ))}
    </section>
  );
}
