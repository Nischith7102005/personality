import { AlertTriangle, Check, Loader2, RotateCcw } from 'lucide-react';
import type { Job, JobSummary } from '../types';
import { Chip, Empty } from './common';

const STAGE_LABEL: Record<string, string> = {
  queued: 'waiting',
  starting: 'starting',
  complete: 'complete',
  failed: 'failed',
  interrupted: 'interrupted',
};

export default function JobsPanel({
  jobs,
  summary,
  onRetry,
  limit = 12,
  showDone = true,
}: {
  jobs: Job[];
  summary: JobSummary;
  onRetry?: (jobId: string) => void;
  limit?: number;
  showDone?: boolean;
}) {
  const visible = jobs.filter((job) => showDone || job.status !== 'done').slice(0, limit);
  if (!visible.length) {
    return <Empty title="Nothing processing">Uploads appear here with their real pipeline stages.</Empty>;
  }
  return (
    <ul className="job-list">
      {visible.map((job) => {
        const running = job.status === 'running';
        const queued = job.status === 'queued';
        const done = job.status === 'done';
        const failed = job.status === 'error';
        return (
          <li key={job.id} className={`job job-${job.status}`}>
            <span className="job-icon">
              {running || queued ? <Loader2 size={15} className="spin" /> : done ? <Check size={15} /> : <AlertTriangle size={15} />}
            </span>
            <div className="job-main">
              <div className="job-top">
                <span className="job-label">{job.label}</span>
                <Chip tone={done ? 'good' : failed ? 'bad' : running ? 'accent' : 'neutral'}>
                  {failed ? 'failed' : STAGE_LABEL[job.stage] ?? job.stage}
                </Chip>
              </div>
              <div className="job-track">
                <div
                  className={`job-fill ${failed ? 'job-fill-bad' : done ? 'job-fill-done' : ''}`}
                  style={{ width: `${Math.round((done ? 1 : job.progress) * 100)}%` }}
                />
              </div>
              <div className="job-detail">
                <span>{job.detail || job.stage}</span>
                <span>{Math.round((done ? 1 : job.progress) * 100)}%</span>
              </div>
              {job.error && <p className="job-error">{job.error}</p>}
            </div>
            {failed && onRetry && (
              <button type="button" className="icon-btn" onClick={() => onRetry(job.id)} title="Retry this job">
                <RotateCcw size={14} />
              </button>
            )}
          </li>
        );
      })}
      {summary.pending > 0 && (
        <li className="job-summary">{summary.pending} step{summary.pending === 1 ? '' : 's'} still running…</li>
      )}
    </ul>
  );
}
