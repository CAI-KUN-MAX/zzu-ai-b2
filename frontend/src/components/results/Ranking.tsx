import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Columns2, ListOrdered } from "lucide-react";
import type { Job, JobMatchItem } from "../../types";
import { Button, Dialog } from "../ui";
import { CompareDialog } from "./CompareDialog";
import { analysisLabel } from "./analysis";

interface RankingProps {
  items: JobMatchItem[];
  selected: JobMatchItem;
  jobs: Record<string, Job>;
  onChoose: (id: string) => void;
}

function RankList({ items, selected, jobs, onChoose }: RankingProps) {
  const list = useRef<HTMLOListElement>(null);
  const index = items.findIndex(item => item === selected);

  useEffect(() => {
    const node = list.current;
    const row = node?.children[index];
    if (!node || !row) return;
    // 从对比或“全部排名”选中岗位时，只滚动排名容器，不打断主页面的阅读位置。
    const visible = node.getBoundingClientRect();
    const target = row.getBoundingClientRect();
    if (visible.width <= 0) return;
    if (target.right > visible.right || target.left < visible.left) node.scrollLeft += target.left - visible.left;
    if (target.bottom > visible.bottom || target.top < visible.top) node.scrollTop += target.top - visible.top;
  }, [index]);

  function move(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const keys: Record<string, number> = {
      ArrowRight: index + 1, ArrowDown: index + 1,
      ArrowLeft: index - 1, ArrowUp: index - 1,
      Home: 0, End: items.length - 1,
    };
    if (!(event.key in keys)) return;
    event.preventDefault();
    const next = Math.max(0, Math.min(items.length - 1, keys[event.key]));
    const buttons = event.currentTarget.closest("ol")?.querySelectorAll("button");
    buttons?.[next]?.focus();
  }

  return (
    <ol className="match-rank-list" ref={list} aria-label="按匹配分从高到低排序">
      {items.map((item, index) => {
        const job = jobs[item.job_id];
        const secondary = [job?.company, job?.cities?.[0], item.score_kind === "estimated" ? "预估分" : analysisLabel(item)].filter(Boolean).join(" · ");
        return (
          <li key={item.job_id}>
            <button
              type="button"
              aria-pressed={selected.job_id === item.job_id}
              tabIndex={selected.job_id === item.job_id ? 0 : -1}
              aria-label={`第 ${index + 1} 名，${item.title}，${item.score} 分，${secondary}`}
              title={`${item.title} · ${secondary}`}
              onClick={() => onChoose(item.job_id)}
              onKeyDown={event => move(event, index)}
            >
              <span className="match-order">{index + 1}</span>
              <span className="match-rank-info">
                <strong>{item.title}</strong>
                <small>{secondary}</small>
              </span>
              <span className="match-rank-score">{item.score}</span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

export function Ranking(props: RankingProps) {
  const [dialog, setDialog] = useState<"all" | "compare" | null>(null);
  const onlyBasic = props.items.filter(item => !item.report && item.analysis_status === "degraded").length;
  const close = () => setDialog(null);

  function choose(id: string) {
    close();
    props.onChoose(id);
  }

  return (
    <aside aria-label="匹配排序" className="match-ranking">
      <header>
        <h2>匹配排名</h2>
        <Button variant="link" size="sm" className="match-show-all" onClick={() => setDialog("all")}>
          <ListOrdered size={17} aria-hidden="true" />全部排名
        </Button>
        {props.items.length > 1 && (
          <Button variant="link" size="sm" onClick={() => setDialog("compare")}>
            <Columns2 size={16} aria-hidden="true" />岗位对比
          </Button>
        )}
      </header>
      <RankList {...props} />
      <p className="report-note">
        {onlyBasic > 0 && `${onlyBasic} 个岗位仅有基础评分。`}匹配结果仅供参考，请以招聘方的最新信息为准。
      </p>
      {dialog === "all" && (
        <Dialog title="全部排名" onClose={close}>
          <RankList {...props} onChoose={choose} />
        </Dialog>
      )}
      {dialog === "compare" && (
        <CompareDialog {...props} onChoose={choose} onClose={close} />
      )}
    </aside>
  );
}
