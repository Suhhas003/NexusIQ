import { describe, expect, it } from "vitest";
import { fmtMoney, fmtNum } from "./chart";

describe("number formatting (display only)", () => {
  it("formats backend decimal strings with Indian grouping", () => {
    expect(fmtMoney("1567701.00")).toBe("₹15,67,701.00");
    expect(fmtMoney("-5200.00")).toBe("−₹5,200.00");
    expect(fmtMoney("10", "USD")).toBe("USD 10.00");
    expect(fmtNum("264.0000")).toBe("264");
  });
  it("never invents a value for missing data", () => {
    expect(fmtMoney(null)).toBe("—");
    expect(fmtNum("")).toBe("—");
    expect(fmtNum("abc")).toBe("abc");
  });
});
