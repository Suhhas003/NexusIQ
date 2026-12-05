import { describe, expect, it } from "vitest";
import { fmtMoney, fmtNum, setDisplayCurrency } from "./chart";

describe("number formatting (display only)", () => {
  it("formats backend decimal strings with Indian grouping", () => {
    expect(fmtMoney("1567701.00")).toBe("₹15,67,701.00");
    expect(fmtMoney("-5200.00")).toBe("−₹5,200.00");
    expect(fmtMoney("10", "USD")).toBe("$10.00");
    expect(fmtMoney("10", "AED")).toBe("AED 10.00");
    expect(fmtNum("264.0000")).toBe("264");
  });
  it("follows the selected organization's currency", () => {
    setDisplayCurrency("GBP");
    expect(fmtMoney("1419176.14")).toBe("£1,419,176.14");
    expect(fmtNum("1234567")).toBe("1,234,567");
    setDisplayCurrency("INR");
    expect(fmtMoney("1567701.00")).toBe("₹15,67,701.00");
  });
  it("never invents a value for missing data", () => {
    expect(fmtMoney(null)).toBe("—");
    expect(fmtNum("")).toBe("—");
    expect(fmtNum("abc")).toBe("abc");
  });
});
