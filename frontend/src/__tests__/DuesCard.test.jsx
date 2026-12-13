import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({
  getCustomersDue: vi.fn(async () => ({
    days: 7,
    total_paise: 68000,
    items: [
      { customer_id: 4, name: "Anil Rao", phone: "9876543210", outstanding_paise: 68000, days_since: 9, never_paid: false },
    ],
  })),
  getCustomerReminder: vi.fn(async () => ({ message: "Pay Rs 680", source: "template", phone: "9876543210" })),
}));

import DuesCard from "../components/DuesCard";
import { getCustomersDue } from "../api";

describe("DuesCard", () => {
  it("lists overdue customers and opens the reminder for one", async () => {
    render(<DuesCard money={(n) => `Rs ${n}`} refreshKey={0} />);
    await waitFor(() => expect(screen.getByText("Anil Rao")).toBeTruthy());
    expect(screen.getByText(/last paid 9 days ago/)).toBeTruthy();
    fireEvent.click(screen.getByText("Remind"));
    expect(screen.getByTestId("reminder-box")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Not paid for"), { target: { value: "0" } });
    await waitFor(() => expect(getCustomersDue).toHaveBeenLastCalledWith(0));
  });
});
