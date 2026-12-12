import { describe, it, expect } from "vitest";
import { parseAmountCorrection, parseQuantityCorrection } from "../draftCorrection.js";

const one = [{ product_name: "Rice", unit_code: "kg" }];
const two = [
  { product_name: "Basmati Rice", unit_code: "kg" },
  { product_name: "Biscuits", unit_code: "pcs" },
];

describe("parseAmountCorrection", () => {
  it("reads common correction phrases", () => {
    expect(parseAmountCorrection("make it six hundred")).toBe("six hundred");
    expect(parseAmountCorrection("No, make it 600.")).toBe("600");
    expect(parseAmountCorrection("change the amount to 250")).toBe("250");
    expect(parseAmountCorrection("Ramesh credit 500")).toBeNull();
    expect(parseAmountCorrection("yes")).toBeNull();
  });
});

describe("parseQuantityCorrection", () => {
  it("applies to the only item when none is named", () => {
    expect(parseQuantityCorrection("make it two kg", one)).toEqual({ index: 0, phrase: "two", unit: "kg" });
    expect(parseQuantityCorrection("no, 2 kg", one)).toEqual({ index: 0, phrase: "2", unit: "kg" });
  });
  it("finds the named item among several", () => {
    expect(parseQuantityCorrection("make biscuits five", two)).toEqual({ index: 1, phrase: "five", unit: null });
    expect(parseQuantityCorrection("make rice 2 kg", two)).toEqual({ index: 0, phrase: "2", unit: "kg" });
  });
  it("asks which item when several and none is named", () => {
    expect(parseQuantityCorrection("make it two", two)).toEqual({ error: "item" });
  });
  it("keeps the spoken unit so a mismatch can be refused", () => {
    expect(parseQuantityCorrection("make it 500 g", one).unit).toBe("g");
  });
  it("ignores ordinary commands and empty drafts", () => {
    expect(parseQuantityCorrection("Ramesh credit 500", one)).toBeNull();
    expect(parseQuantityCorrection("make it two", [])).toBeNull();
  });
});
