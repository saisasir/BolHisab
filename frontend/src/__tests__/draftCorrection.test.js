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

import {
  parseCustomerCorrection,
  parsePaymentCorrection,
  resolveCustomerName,
  saleSpeech,
} from "../draftCorrection";

describe("customer, payment and read-back helpers", () => {
  it("parses customer corrections", () => {
    expect(parseCustomerCorrection("No, the customer is Suresh")).toBe("Suresh");
    expect(parseCustomerCorrection("customer is Mahesh Gupta.")).toBe("Mahesh Gupta");
    expect(parseCustomerCorrection("change customer to Dinesh")).toBe("Dinesh");
    expect(parseCustomerCorrection("make it 600")).toBeNull();
  });

  it("parses payment corrections", () => {
    expect(parsePaymentCorrection("Change cash payment to 200")).toEqual({ method: "cash", phrase: "200" });
    expect(parsePaymentCorrection("make upi two hundred")).toEqual({ method: "upi", phrase: "two hundred" });
    expect(parsePaymentCorrection("make it 600")).toBeNull();
  });

  it("resolves names without guessing between two people", () => {
    const list = [{ name: "Mahesh Gupta" }, { name: "Mahesh Kumar" }, { name: "Dinesh" }];
    expect(resolveCustomerName("dinesh", list)).toEqual({ customer: list[2] });
    expect(resolveCustomerName("Mahesh", list)).toEqual({ ambiguous: ["Mahesh Gupta", "Mahesh Kumar"] });
    expect(resolveCustomerName("Mahesh Kumar", list)).toEqual({ customer: list[1] });
    expect(resolveCustomerName("Zed", list)).toEqual({ none: true });
  });

  it("reads back customer, items, total and the cash and credit split", () => {
    const draft = {
      customer_name: "Suresh",
      items: [{ product_name: "rice", quantity: 2, unit_code: "kg", selling_price: "60.00" }],
      payments: [{ method: "cash", amount: 100 }],
    };
    expect(saleSpeech(draft)).toBe(
      "Suresh, 2 kg rice, total 120 rupees. 100 rupees paid by cash and 20 rupees credit. Say yes to save, or no to cancel."
    );
  });
});
