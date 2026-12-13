import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({
  getCustomerReminder: vi.fn(async (_id, language) => ({
    message: `msg-${language} Rs 680`,
    source: "template",
    phone: "9876543210",
  })),
}));

import ReminderBox from "../components/ReminderBox";
import { getCustomerReminder } from "../api";

describe("ReminderBox", () => {
  it("writes a reminder in the chosen language and links to WhatsApp", async () => {
    render(<ReminderBox customerId={7} />);
    fireEvent.change(screen.getByLabelText("Reminder language"), { target: { value: "hi" } });
    fireEvent.click(screen.getByText("Write reminder"));
    await waitFor(() => expect(screen.getByTestId("reminder-text").textContent).toContain("msg-hi"));
    expect(getCustomerReminder).toHaveBeenCalledWith(7, "hi");
    const link = screen.getByText("Open in WhatsApp");
    expect(link.getAttribute("href")).toContain("https://wa.me/919876543210?text=");
  });
});
