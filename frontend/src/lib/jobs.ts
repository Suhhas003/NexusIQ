import type { Job } from "./api";

export const isFinished = (j: Job) => j.status === "succeeded" || j.status === "failed";

/**
 * Poll a background job until it finishes. `onUpdate` sees every intermediate state.
 * Rejects if the job has not finished after `timeoutMs` (the job itself keeps running server-side).
 */
export async function waitForJob(
  fetchJob: (id: string) => Promise<Job>,
  first: Job,
  onUpdate: (j: Job) => void = () => {},
  { intervalMs = 800, timeoutMs = 300_000, sleep = (ms: number) => new Promise((r) => setTimeout(r, ms)) } = {},
): Promise<Job> {
  let job = first;
  onUpdate(job);
  const started = Date.now();
  while (!isFinished(job)) {
    if (Date.now() - started > timeoutMs) throw new Error("Job is still running; check back on this page later.");
    await sleep(intervalMs);
    job = await fetchJob(job.id);
    onUpdate(job);
  }
  return job;
}
