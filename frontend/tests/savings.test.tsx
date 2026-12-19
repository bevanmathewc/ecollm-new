import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Dashboard } from "../src/components/Dashboard";
import type { TelemetrySummary } from "../src/api/client";
import { defaultTelemetry, fakeApi } from "./fixtures";

const summary: TelemetrySummary = {
  ...defaultTelemetry,
  enabled: true,
  sample_count: 4,
  tokens: {
    local_requests: 3,
    local_input_tokens: 1_000_000,
    local_output_tokens: 500_000,
    local_requests_without_counts: 1,
    cloud_requests: 1,
    cloud_input_tokens: 200,
    cloud_output_tokens: 100,
    cloud_requests_without_counts: 0,
  },
  escalation_signal_counts: { refusal: 2, cut_off: 1 },
  daily_routes: [{ day: "2026-12-18", local: 3, cloud: 1 }],
};

describe("Token savings", () => {
  beforeEach(() => {
    document.cookie = "ecolm_cloud_price=; Max-Age=0; Path=/";
  });

  it("shows avoided tokens and only estimates money once a price is set", async () => {
    const api = fakeApi();
    api.getTelemetry = vi.fn().mockResolvedValue(summary);
    render(<Dashboard api={api} connection="ready" />);
    expect(
      await screen.findByText(new Intl.NumberFormat().format(1_500_000)),
    ).toBeInTheDocument();
    expect(screen.getByText("75% of answers")).toBeInTheDocument();
    expect(screen.getByText("set a cloud price below")).toBeInTheDocument();
    expect(
      screen.getByText(/1 local answer without token counts/),
    ).toBeInTheDocument();
    expect(screen.getByText("Refused or unsure")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/per 1M input/), "1");
    await userEvent.type(screen.getByLabelText(/per 1M output/), "2");
    expect(screen.getByText("$2.0000")).toBeInTheDocument();
  });
});
