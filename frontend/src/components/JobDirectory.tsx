import { useEffect, useMemo, useState } from "react";
import { Check, ChevronDown, ChevronRight, LoaderCircle, Search, Sparkles } from "lucide-react";
import { useJobRecommendations } from "../lib/useJobRecommendations";
import type { JobWorkspace } from "../lib/useJobWorkspace";
import type { Job } from "../types";
import { jobCities } from "../lib/jobCatalogue";
import { cityLabel } from "./JobGlyph";
import { JobJdDialog } from "./JobJdDialog";
import { Button, EmptyState, Input, Skeleton } from "./ui";
import "../styles/job-directory.css";

const PAGE_SIZE = 12;
const ALL = "全部";
const RECOMMENDED = "为你推荐";

function FilterSelect({ label, options, value, onChange }: {
  label: string;
  options: string[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className="jobs-select" data-active={!!value}>
      <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">全部{label}</option>
        {options.map((option) => <option key={option}>{option}</option>)}
      </select>
      <ChevronDown size={16} aria-hidden />
    </label>
  );
}

function JobSkeleton() {
  return (
    <div className="surface jobs-loading" aria-busy="true" aria-label="正在加载岗位">
      {[0, 1, 2, 3].map((key) => (
        <div key={key}>
          <span><Skeleton style={{ width: "70%" }} /><Skeleton /></span>
        </div>
      ))}
    </div>
  );
}

function JobRow({ job, reason, score, scoreKind, active, disabled, onToggle, onDetail }: {
  job: Job;
  reason?: string;
  score?: number;
  scoreKind?: "estimated" | "final";
  active: boolean;
  disabled: boolean;
  onToggle: () => void;
  onDetail: () => void;
}) {
  return (
    <li className="job-row" data-active={active}>
      <button
        type="button" className="job-choice" aria-pressed={active} disabled={disabled}
        onClick={onToggle} aria-label={`${job.title}，${job.company}`}
        aria-describedby={`meta-${job.job_id}`}
      >
        <span className="job-summary">
          <strong>{job.title}</strong>
          <span id={`meta-${job.job_id}`}>
            {job.company} · {cityLabel(job.cities)} · {job.education}
            {job.application_status === "unverified" && <b> · 待核验</b>}
          </span>
          {reason && <span className="job-reason">{reason}</span>}
          {typeof score === "number" && <span className="job-reason">{scoreKind === "final" ? "综合匹配度" : "预估分"} {score}</span>}
        </span>
        <span aria-hidden="true" className="job-check"><Check size={15} /></span>
      </button>
      <button type="button" className="job-more" onClick={onDetail} aria-haspopup="dialog"
        aria-label={`查看 ${job.title} 的岗位详情`}>
        <span>详情</span><ChevronRight size={16} />
      </button>
    </li>
  );
}

export function JobDirectory({ workspace, disabled }: { workspace: JobWorkspace; disabled: boolean }) {
  const { jobs, resume, selected, toggleJob, atLimit, index, loading, retry, error } = workspace;
  const rec = useJobRecommendations(resume?.resumeId);
  const [detail, setDetail] = useState<Job | null>(null);
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState<string | null>(null);
  const [education, setEducation] = useState("");
  const [city, setCity] = useState("");
  const [count, setCount] = useState(PAGE_SIZE);
  const activeCategory = category ?? (resume ? RECOMMENDED : ALL);
  const recommended = activeCategory === RECOMMENDED && !!resume;
  const filtering = !!(search.trim() || education || city || (activeCategory !== ALL && !recommended));

  const filters = useMemo(() => {
    const categories = new Map<string, number>([[ALL, jobs.length]]);
    const openCount = jobs.filter((job) => job.application_status === "open").length;
    const cities = new Map<string, number>();
    const degrees = new Set<string>();
    for (const job of jobs) {
      categories.set(job.category, (categories.get(job.category) ?? 0) + 1);
      degrees.add(job.education);
      for (const city of jobCities(job)) cities.set(city, (cities.get(city) ?? 0) + 1);
    }
    return {
      categories: Array.from(categories.entries()),
      degrees: Array.from(degrees),
      cities: Array.from(cities.entries()).sort((a, b) => b[1] - a[1]).map(([name]) => name),
      openCount,
    };
  }, [jobs]);

  const visible = useMemo(() => {
    if (recommended) return rec.items.map((item) => index[item.job_id]).filter(Boolean);
    const terms = search.trim().toLowerCase().split(/\s+/);
    return jobs.filter((job) => {
      if (activeCategory !== ALL && activeCategory !== job.category) return false;
      if (education && job.education !== education) return false;
      if (city && !jobCities(job).includes(city)) return false;
      const text = [job.title, job.company, job.category, ...job.cities, ...job.majors].join(" ").toLowerCase();
      return terms.every((term) => text.includes(term));
    });
  }, [jobs, index, activeCategory, city, education, search, recommended, rec.items]);

  useEffect(() => setCount(PAGE_SIZE), [activeCategory, city, education, search]);
  useEffect(() => {
    if (!resume && category === RECOMMENDED) setCategory(null);
  }, [resume, category]);

  function startFilter(set: (value: string) => void, value: string) {
    if (recommended || !category) setCategory(ALL);
    set(value);
  }

  function reset(next = ALL) {
    setCategory(next);
    setSearch("");
    setEducation("");
    setCity("");
  }

  const waiting = recommended && rec.loading;
  const recError = recommended && rec.error;
  const chosen = !!detail && selected.includes(detail.job_id);

  return (
    <section className="job-directory" aria-label="岗位目录">
      <div className="jobs-filters">
        <div className="jobs-filter-line">
          <label className="jobs-query">
            <Search size={19} aria-hidden />
            <Input type="search" aria-label="搜索岗位或公司" placeholder="搜索岗位或公司"
              value={search} onChange={(e) => startFilter(setSearch, e.target.value)} />
          </label>
          <FilterSelect label="城市" options={filters.cities} value={city}
            onChange={(value) => startFilter(setCity, value)} />
          <FilterSelect label="学历" options={filters.degrees} value={education}
            onChange={(value) => startFilter(setEducation, value)} />
        </div>
        <p className="muted jobs-count-note">全部可匹配 {filters.categories[0]?.[1] ?? 0} 个，其中开放岗位 {filters.openCount} 个。</p>
        <div className="jobs-categories-wrap">
          <div className="jobs-categories" role="group" aria-label="专业类别">
            {resume && <button type="button" aria-pressed={recommended} onClick={() => reset(RECOMMENDED)}>
              <Sparkles size={15} />{RECOMMENDED}
            </button>}
            {filters.categories.map(([name, count]) => (
              <button type="button" key={name} aria-pressed={name === activeCategory}
                onClick={() => setCategory(name)}>
                {name === ALL ? `全部可匹配` : name}<span className="num">{count}</span>
              </button>
            ))}
          </div>
          <span className="jobs-scroll-hint" aria-hidden="true" />
        </div>
      </div>
      {loading ? <JobSkeleton /> : error ? (
        <div className="surface" role="alert">
          <EmptyState title="岗位目录加载失败" description={error}>
            <Button onClick={retry}>重新加载</Button>
          </EmptyState>
        </div>
      ) : (
        <>
          {(filtering || waiting || recError) && (
            <div className="job-list-status" role={recError ? "alert" : "status"}>
              {recError ? (
                <><span>{recError}</span><Button variant="link" size="sm" onClick={rec.retry}>重试</Button></>
              ) : waiting ? (
                <><LoaderCircle className="animate-spin" size={16} /><span>正在根据简历更新推荐…</span></>
              ) : (
                <>
                  <span>找到 {visible.length} 个岗位</span>
                  <Button variant="link" size="sm" onClick={() => reset()}>清除筛选</Button>
                </>
              )}
            </div>
          )}
          {!visible.length ? waiting ? <JobSkeleton /> : (
            <div className="surface">
              <EmptyState title={recommended ? "暂无推荐岗位" : filtering ? "未找到符合条件的岗位" : "暂无岗位"}
                description={recommended ? "你仍可以在岗位库中自行选择。" : filtering ? "试试其他关键词或筛选条件。" : undefined}>
                {recommended && <Button onClick={() => reset()}>浏览全部岗位</Button>}
              </EmptyState>
            </div>
          ) : (
            <ul className="jobs-list surface">
              {visible.slice(0, count).map((job) => (
                <JobRow
                  key={job.job_id} job={job}
                  active={selected.includes(job.job_id)}
                  disabled={disabled || (atLimit && !selected.includes(job.job_id))}
                  reason={recommended ? rec.items.find((item) => item.job_id === job.job_id)?.reason || undefined : undefined}
                  score={recommended ? rec.items.find((item) => item.job_id === job.job_id)?.score : undefined}
                  scoreKind={recommended ? rec.items.find((item) => item.job_id === job.job_id)?.score_kind : undefined}
                  onToggle={() => toggleJob(job.job_id)}
                  onDetail={() => setDetail(job)}
                />
              ))}
            </ul>
          )}
          {visible.length > count && (
            <Button variant="link" className="job-show-more" onClick={() => setCount((prev) => prev + PAGE_SIZE)}>
              加载更多（还剩 {visible.length - count} 个）<ChevronDown size={16} />
            </Button>
          )}
        </>
      )}
      {detail && (
        <JobJdDialog
          job={detail}
          selected={chosen}
          disabled={disabled || (atLimit && !chosen)}
          onToggle={() => toggleJob(detail.job_id)}
          onClose={() => setDetail(null)}
        />
      )}
    </section>
  );
}
