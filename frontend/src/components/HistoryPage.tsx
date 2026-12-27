import { ChevronRight, FileText, History, ListChecks, Sparkles, Trash2 } from "lucide-react";
import { useState } from "react";
import type { MatchRecord, StoredResume } from "../lib/jobMatchStorage";
import { Button, Dialog, EmptyState } from "./ui";
import "../styles/history.css";

interface HistoryProps {
  resume: StoredResume | null;
  records: MatchRecord[];
  onOpen: (record: MatchRecord) => void;
  onClear: () => void;
  onBrowse: () => void;
  onHome: () => void;
}

const date = new Intl.DateTimeFormat("zh-CN", {
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

export function HistoryPage({ resume, records, onOpen, onClear, onBrowse, onHome }: HistoryProps) {
  const [confirm, setConfirm] = useState(false);
  return (
    <div className="container-page history-page">
      <header className="page-heading">
        <h1 className="page-title">历史记录</h1>
        <p className="page-subtitle">此浏览器保留过去 24 小时内最近 10 次匹配。</p>
      </header>
      <div className="history-grid">
        <section>
          <header className="history-heading">
            <h2>最近匹配</h2>
            {records.length > 0 && (
              <Button variant="link" size="sm" onClick={() => setConfirm(true)}>
                <Trash2 size={16} />
                清空记录
              </Button>
            )}
          </header>
          <div className="surface">
            {records.length ? (
              <ul className="history-list">
                {records.map((record) => (
                  <li key={record.taskId}>
                    <button onClick={() => onOpen(record)}>
                      <span className="history-icon">
                        {record.mode === "recommend" ? <Sparkles size={21} /> : <ListChecks size={21} />}
                      </span>
                      <span className="history-summary">
                        <strong>
                          {record.mode === "recommend"
                            ? "为我推荐"
                            : `自主选岗 · ${record.jobIds.length} 个岗位`}
                        </strong>
                        <span>{record.resumeName}</span>
                      </span>
                      <time dateTime={new Date(record.savedAt).toISOString()}>
                        {date.format(record.savedAt)}
                      </time>
                      <ChevronRight size={18} />
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyState
                icon={<History size={40} />}
                title="还没有匹配记录"
                description="发起匹配后，可以从这里回到岗位排名和简历诊断。"
              >
                <Button onClick={resume ? onBrowse : onHome}>{resume ? "选择岗位" : "去上传简历"}</Button>
              </EmptyState>
            )}
          </div>
        </section>
        <aside>
          <div className="history-heading">
            <h2>当前简历</h2>
          </div>
          <div className="history-resume surface">
            <FileText size={28} />
            <strong>{resume?.name || "还没有上传简历"}</strong>
            {resume && (
              <p>
                {resume.status === "ready" ? "已解析" : "建议核对原文"} · {date.format(resume.savedAt)}
              </p>
            )}
            <Button variant="link" onClick={onHome}>
              {resume ? "管理简历" : "上传简历"}
              <ChevronRight size={16} />
            </Button>
          </div>
          <p className="history-help">
            要继续模拟面试，请在本标签页打开对应的匹配记录，选择原岗位后进入面试。
          </p>
        </aside>
      </div>
      {confirm && (
        <Dialog
          title="清空匹配记录？"
          size="sm"
          onClose={() => setConfirm(false)}
          footer={
            <>
              <Button variant="secondary" onClick={() => setConfirm(false)}>
                取消
              </Button>
              <Button
                variant="danger"
                onClick={() => {
                  onClear();
                  setConfirm(false);
                }}
              >
                确认清空
              </Button>
            </>
          }
        >
          本机当前身份下的匹配记录将被移除，无法恢复。已上传的简历和选岗清单会保留。
        </Dialog>
      )}
    </div>
  );
}
