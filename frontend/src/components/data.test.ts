import { describe, expect, it, vi } from "vitest";

vi.mock("@/lib/auth", () => ({ useAuth: () => ({ currentOrg: null }) }));

import { syntheticLabel } from "./data";
import type { DataMix } from "@/lib/api";

const mix = (label: DataMix["label"], text: string): DataMix =>
  ({ label, text, detail: "why", real_kinds: [], synthetic_kinds: [] });

describe("syntheticLabel", () => {
  it("keeps the plain label for a fully synthetic organization or an unknown mix", () => {
    expect(syntheticLabel(null).text).toBe("Synthetic data");
    expect(syntheticLabel(mix("synthetic", "Synthetic data")).text).toBe("Synthetic data");
  });

  it("names real sales with a rebuilt finance side", () => {
    const m = mix("real_sales_rebuilt_finance", "Real sales + rebuilt finance");
    expect(syntheticLabel(m)).toMatchObject({ text: "Real sales + rebuilt finance", tone: "amber", title: "why" });
    expect(syntheticLabel(m, "dataset").text).toBe("Rebuilt (assumed)");
  });

  it("names a general mix", () => {
    expect(syntheticLabel(mix("mixed", "Mixed real and synthetic data")).text).toBe("Mixed real and synthetic data");
  });
});
