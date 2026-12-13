import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({
  getDailySummary: vi.fn(async (language) => ({ message: `summary-${language}`, source: "ai" })),
}));

import SummaryCard from "../components/SummaryCard";
import { getDailySummary } from "../api";

describe("SummaryCard", () => {
  it("writes the summary in the chosen language", async () => {
    render(<SummaryCard />);
    fireEvent.change(screen.getByLabelText("Summary language"), { target: { value: "te" } });
    fireEvent.click(screen.getByText("Write summary"));
    await waitFor(() => expect(screen.getByTestId("summary-text").textContent).toBe("summary-te"));
    expect(getDailySummary).toHaveBeenCalledWith("te");
    expect(screen.getByText(/Worded by AI/)).toBeTruthy();
  });
});
