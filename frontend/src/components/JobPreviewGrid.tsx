import { Check, ChevronRight } from "lucide-react";
import type { Job } from "../types";
import { cityLabel, JobGlyph } from "./JobGlyph";
import "../styles/job-glyph.css";

interface JobPreviewGridProps {
  jobs: Job[];
  selectedIds: string[];
  onOpen: (job: Job) => void;
}

export function JobPreviewGrid({ jobs, selectedIds, onOpen }: JobPreviewGridProps) {
  return (
    <div className="preview-grid fade-in">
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
  );
}
