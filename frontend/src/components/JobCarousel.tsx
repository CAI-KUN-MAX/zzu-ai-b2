import { useEffect, useRef, useState } from "react";
import { Check, ChevronLeft, ChevronRight } from "lucide-react";
import type { Job } from "../types";
import { cityLabel, JobGlyph } from "./JobGlyph";
import { Button } from "./ui";
import "../styles/job-glyph.css";

interface JobCarouselProps {
  jobs: Job[];
  selectedIds: string[];
  onOpen: (job: Job) => void;
}

export function JobCarousel({ jobs, selectedIds, onOpen }: JobCarouselProps) {
  const track = useRef<HTMLDivElement>(null);
  const [atStart, setAtStart] = useState(true);
  const [atEnd, setAtEnd] = useState(true);

  useEffect(() => {
    const el = track.current!;
    function measure() {
      setAtStart(el.scrollLeft <= 2);
      setAtEnd(el.scrollWidth - el.clientWidth - el.scrollLeft <= 2);
    }
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    el.addEventListener("scroll", measure, { passive: true });
    return () => {
      observer.disconnect();
      el.removeEventListener("scroll", measure);
    };
  }, [jobs]);

  function move(direction: 1 | -1) {
    const el = track.current!;
    const first = el.firstElementChild as HTMLElement;
    const distance = first.offsetWidth + parseFloat(getComputedStyle(el).columnGap);
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    el.scrollBy({ left: direction * distance, behavior: reduced ? "auto" : "smooth" });
  }

  return (
    <>
      {!(atStart && atEnd) && (
        <div className="preview-nav">
          <Button variant="ghost" size="icon" aria-label="上一张岗位卡片" disabled={atStart} onClick={() => move(-1)}>
            <ChevronLeft size={18} />
          </Button>
          <Button variant="ghost" size="icon" aria-label="下一张岗位卡片" disabled={atEnd} onClick={() => move(1)}>
            <ChevronRight size={18} />
          </Button>
        </div>
      )}
      <div ref={track} className="preview-track fade-in">
        {jobs.map((job) => (
          <button key={job.job_id} type="button" className="preview-item"
            onClick={() => onOpen(job)} aria-haspopup="dialog">
            <JobGlyph job={job} />
            <span className="preview-info">
              <strong title={job.title}>{job.title}</strong>
              <span>{job.company} · {cityLabel(job.cities)}</span>
            </span>
            {selectedIds.includes(job.job_id) ? (
              <span className="preview-selected"><Check size={16} /><span className="sr-only">已选</span></span>
            ) : <ChevronRight size={17} />}
          </button>
        ))}
      </div>
    </>
  );
}
