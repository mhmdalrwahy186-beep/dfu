import { describe, expect, it } from "vitest";
import { countdown, fmtNum, fmtR, fmtTime, statusTone } from "./format";

describe("format", () => {
  it("formats Oman time (UTC+4, no DST)", () => {
    expect(fmtTime("2026-07-01T10:00:00Z", "en", false)).toBe("14:00");
    expect(fmtTime("2026-01-01T22:30:00Z", "en", false)).toBe("02:30");
    expect(fmtTime(null)).toBe("–");
  });
  it("formats numbers and R multiples", () => {
    expect(fmtNum(2650.5)).toBe("2,650.50");
    expect(fmtNum(null)).toBe("–");
    expect(fmtR(1.234)).toBe("+1.23R");
    expect(fmtR(-1)).toBe("-1.00R");
  });
  it("countdown and status tones", () => {
    const now = Date.parse("2026-12-07T10:00:00Z");
    expect(countdown("2026-12-07T11:30:00Z", now)).toBe("1h 30m");
    expect(countdown("2026-12-07T09:00:00Z", now)).toBe("released");
    expect(statusTone("tp2_reached")).toBe("green");
    expect(statusTone("stop_loss_reached")).toBe("red");
  });
});
