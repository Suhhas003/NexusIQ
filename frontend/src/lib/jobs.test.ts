import { describe, expect, it } from "vitest";
import type { Job } from "./api";
import { waitForJob } from "./jobs";

const job = (status: Job["status"], progress = 0): Job => ({
  id: "j1", kind: "commit", status, progress, params: {}, result: null, error: null,
  created_at: "", started_at: null, finished_at: null,
});

describe("waitForJob", () => {
  it("polls until the job finishes and reports each state", async () => {
    const states = [job("running", 50), job("succeeded", 100)];
    const seen: string[] = [];
    const final = await waitForJob(async () => states.shift()!, job("queued"), (j) => seen.push(j.status),
      { sleep: async () => {} });
    expect(final.status).toBe("succeeded");
    expect(seen).toEqual(["queued", "running", "succeeded"]);
  });

  it("returns immediately for a finished job and surfaces failures as a failed job", async () => {
    const final = await waitForJob(async () => { throw new Error("should not poll"); }, job("failed"));
    expect(final.status).toBe("failed");
  });

  it("times out without pretending the job finished", async () => {
    await expect(waitForJob(async () => job("running"), job("running"), undefined,
      { sleep: async () => {}, timeoutMs: -1 })).rejects.toThrow(/still running/);
  });
});
