import { describe, expect, it, vi } from "vitest";

import { mockApi } from "../../test/api";
import { type Entry, mergeReports, parseNumbers, type Report, runInvoices, runStep, summary, visibleEntries } from "./api";

const entry = (status: Entry["status"], messages: string[] = []): Entry => ({
  dolibarr_id: Math.random(),
  ref: status,
  name: "",
  status,
  messages,
  changes: [],
});

const part = (counts: Report["counts"], next_offset: number | null, total = 3): Report => ({
  applied: false,
  counts,
  notes: [],
  entries: [],
  total,
  next_offset,
});

describe("Dolibarr-Import", () => {
  it("fasst Zähler zusammen", () => {
    expect(summary({ created: 3, rejected: 1 })).toBe("3 neu · 1 abgelehnt");
    expect(summary({})).toBe("keine Datensätze");
    const merged = mergeReports(part({ created: 2 }, 2), part({ created: 1, rejected: 1 }, null));
    expect(merged.counts).toEqual({ created: 3, rejected: 1 });
  });

  it("liest Kundennummern zum Auslassen", () => {
    expect(parseNumbers(" 100001, 000002;100001  x ")).toEqual(["100001", "000002", "x"]);
    expect(parseNumbers("")).toEqual([]);
  });

  it("zeigt Abgelehnte zuerst, Unveränderte ohne Hinweis nur auf Wunsch", () => {
    const list = [entry("created"), entry("unchanged"), entry("unchanged", ["Hinweis"]), entry("rejected")];
    expect(visibleEntries(list, false).map((e) => e.status)).toEqual(["rejected", "created", "unchanged"]);
    expect(visibleEntries(list, true)).toHaveLength(4);
  });

  it("holt Rechnungen in Paketen und passt danach den Nummernkreis an", async () => {
    const offsets: number[] = [];
    const skips: unknown[] = [];
    mockApi({
      "POST /api/dolibarr/invoices": (body) => {
        const { offset, skip } = body as { offset: number; skip: string[] };
        offsets.push(offset);
        skips.push(skip);
        return [200, part({ created: offset === 0 ? 2 : 1 }, offset === 0 ? 2 : null)];
      },
      "POST /api/dolibarr/invoices/finish": (body) => {
        skips.push((body as { skip: string[] }).skip);
        return [200, { ...part({}, null, 0), notes: ["ab 197"] }];
      },
    });
    const progress = vi.fn();
    const report = await runInvoices(false, progress, ["000001"]);
    expect(offsets).toEqual([0, 2]);
    expect(skips).toEqual([["000001"], ["000001"], ["000001"]]);
    expect(progress).toHaveBeenLastCalledWith(3, 3);
    expect(report.counts).toEqual({ created: 3 });
    expect(report.notes).toEqual(["ab 197"]);
    expect(report.total).toBe(3);
  });
});

describe("runStep", () => {
  it("ruft den Schritt Bankverbindungen mit Probelauf auf", async () => {
    const bodies: unknown[] = [];
    mockApi({
      "POST /api/dolibarr/bank-accounts": (body) => {
        bodies.push(body);
        return [200, { applied: false, counts: { created: 1 }, entries: [], notes: [] }];
      },
    });
    const report = await runStep("bank-accounts", false);
    expect(bodies).toEqual([{ apply: false }]);
    expect(report.counts).toEqual({ created: 1 });
  });
});
