import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api';
import type { Job, JobSummary } from '../types';

const EMPTY_SUMMARY: JobSummary = { counts: {}, active: null, pending: 0, failed: 0 };

/**
 * Live job state. Polls the engine while work is pending and stops as soon as
 * everything is finished, so progress shown in the UI is always the server's.
 */
export function useJobs(personId: string | null) {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [summary, setSummary] = useState<JobSummary>(EMPTY_SUMMARY);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<number | null>(null);
  const mounted = useRef(true);

  const refresh = useCallback(async () => {
    if (!personId) return;
    try {
      const payload = await api.listJobs(personId);
      if (!mounted.current) return;
      setJobs(payload.jobs);
      setSummary(payload.summary);
      setError(null);
    } catch (err) {
      if (!mounted.current) return;
      setError(err instanceof Error ? err.message : 'Could not read job state');
    }
  }, [personId]);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    setJobs([]);
    setSummary(EMPTY_SUMMARY);
    if (!personId) return;
    let cancelled = false;

    const loop = async () => {
      if (cancelled) return;
      await refresh();
      if (cancelled) return;
      timer.current = window.setTimeout(loop, 1100);
    };
    void loop();
    return () => {
      cancelled = true;
      if (timer.current) window.clearTimeout(timer.current);
    };
  }, [personId, refresh]);

  const retry = useCallback(
    async (jobId: string) => {
      await api.retryJob(jobId);
      await refresh();
    },
    [refresh],
  );

  return { jobs, summary, error, refresh, retry };
}
