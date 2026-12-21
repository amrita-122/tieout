import { describe, expect, it } from "vitest";
import { askStream, citedIds, parseSse, questionForChange, scoped } from "./ask";

const ev = (change_type: string, concept_or_item: string) =>
  ({
    entity: "Corning",
    change: { change_type, concept_or_item },
    old_document: { fiscal_period: "FY2022" },
    new_document: { fiscal_period: "FY2023" },
  }) as unknown as Parameters<typeof questionForChange>[0];

describe("parseSse", () => {
  it("keeps an event split across chunks", () => {
    const a = parseSse('event: progress\ndata: {"stage":"route"}\n\nevent: ans');
    expect(a.events).toEqual([{ event: "progress", data: { stage: "route" } }]);
    const b = parseSse(`${a.rest}wer\ndata: {"answer":"x"}\n\n`);
    expect(b.events).toEqual([{ event: "answer", data: { answer: "x" } }]);
    expect(b.rest).toBe("");
  });
});

describe("questionForChange", () => {
  it("fills in company, concept and periods", () => {
    expect(questionForChange(ev("numeric", "OperatingIncome"))).toBe(
      "Why did Corning's operating income change from FY2022 to FY2023?",
    );
    expect(questionForChange(ev("numeric", "EPSDiluted"))).toContain("EPS diluted");
    expect(questionForChange(ev("restatement", "Revenue"))).toContain("FY2022 revenue restated in the FY2023");
  });
  it("uses the old filing for a removed risk and stays under the length cap", () => {
    expect(questionForChange(ev("risk_removed", "COVID-19"))).toContain("FY2022 filing");
    expect(questionForChange(ev("risk_added", "x".repeat(2000))).length).toBeLessThan(1000);
  });
});

it("adds the chosen company only when the question does not name it", () => {
  expect(scoped("What drove sales?", "Nike")).toBe("Nike: What drove sales?");
  expect(scoped("What drove nike sales?", "Nike")).toBe("What drove nike sales?");
  expect(scoped(" q ", "")).toBe("q");
});

it("lists cited ids", () => {
  expect([...citedIds("**Up** [F1, F3], 5% [K2] [C10] [x]")]).toEqual(["F1", "F3", "K2", "C10"]);
});

describe("askStream", () => {
  it("sends the chosen mode", async () => {
    let sent = "";
    globalThis.fetch = (async (_u: string, init: RequestInit) => {
      sent = String(init.body);
      const body = new Blob(['event: answer\ndata: {"answer":"x","mode":"agent"}\n\n']).stream();
      return new Response(body, { status: 200 });
    }) as typeof fetch;
    const a = await askStream("q", () => {}, undefined, "agent");
    expect(JSON.parse(sent)).toEqual({ question: "q", mode: "agent" });
    expect(a.mode).toBe("agent");
  });
});
