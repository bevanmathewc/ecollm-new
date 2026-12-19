import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { App } from "../src/App";
import { ApiError, type ChatResponse } from "../src/api/client";
import {
  answer,
  defaultTelemetry,
  fakeApi,
  health,
  proposal,
} from "./fixtures";

const cloudAnswer: ChatResponse = {
  ...answer,
  request_id: "0b3c8e55-6a0f-4f0e-9d34-3f1f2f7f9a10",
  answer: "A synthetic cloud answer.",
  route: "cloud",
  model_id: "mock-cloud",
  reason: "user_requested",
  escalated_from: answer.request_id,
};

async function ask(
  api = fakeApi(),
  mode: "auto_cloud" | "ask_before_cloud" = "auto_cloud",
) {
  // The saved mode, so the restore on sign-in does not race the test.
  vi.mocked(api.getWorkspaceState).mockResolvedValue({
    ...(await api.getWorkspaceState()),
    mode,
  });
  render(<App api={api} />);
  const user = userEvent.setup();
  const label = mode === "auto_cloud" ? "Auto cloud" : "Ask first";
  await waitFor(() =>
    expect(screen.getByRole("radio", { name: label })).toBeChecked(),
  );
  await user.type(screen.getByLabelText("Your message"), "Synthetic question");
  await user.click(screen.getByRole("button", { name: "Send message" }));
  await screen.findByText(answer.answer);
  return { api, user };
}
const button = () =>
  screen.queryByRole("button", { name: "Escalate to cloud" });

describe("Escalate to cloud", () => {
  it("is offered only in ask-first and auto-cloud modes", async () => {
    const { user } = await ask();
    expect(button()).toBeEnabled();
    await user.click(screen.getByRole("radio", { name: "Ask first" }));
    expect(button()).toBeEnabled();
    await user.click(screen.getByRole("radio", { name: "Local" }));
    expect(button()).toBeNull();
    await user.click(screen.getByRole("radio", { name: "Cloud" }));
    expect(button()).toBeNull();
  });

  it("re-asks the prompt, shows both answers and drops the rejected one from context", async () => {
    const api = fakeApi();
    vi.mocked(api.chat)
      .mockResolvedValueOnce(answer)
      .mockResolvedValueOnce(cloudAnswer)
      .mockResolvedValueOnce(answer);
    const { user } = await ask(api);
    await user.click(button()!);
    await screen.findByText(cloudAnswer.answer);
    expect(screen.getByText(answer.answer)).toBeVisible();
    expect(screen.getByText("Escalated by you")).toBeVisible();
    expect(button()).toBeNull();
    expect(vi.mocked(api.chat).mock.calls[1]?.[0]).toMatchObject({
      prompt: "Synthetic question",
      mode: "auto_cloud",
      escalate_from: answer.request_id,
    });
    await user.type(screen.getByLabelText("Your message"), "Follow-up");
    await user.click(screen.getByRole("button", { name: "Send message" }));
    await waitFor(() => expect(api.chat).toHaveBeenCalledTimes(3));
    expect(vi.mocked(api.chat).mock.calls[2]?.[0].history).toEqual([
      { role: "user", content: "Synthetic question" },
      { role: "assistant", content: cloudAnswer.answer },
    ]);
  });

  it("asks for approval first and keeps the local answer when declined", async () => {
    const api = fakeApi();
    vi.mocked(api.chat)
      .mockResolvedValueOnce(answer)
      .mockResolvedValueOnce({
        ...proposal(),
        reason: "user_requested",
        best_local_answer: null,
      });
    vi.mocked(api.approval).mockResolvedValue({
      request_id: answer.request_id,
      status: "cancelled",
      reason: "decline",
    });
    const { user } = await ask(api, "ask_before_cloud");
    await user.click(button()!);
    await screen.findByRole("dialog");
    await user.click(
      screen.getByRole("button", { name: /decline|don.t send|keep/i }),
    );
    expect(
      await screen.findByText(
        "Cloud request declined. Your local answer is kept.",
      ),
    ).toBeVisible();
    expect(screen.getByText(answer.answer)).toBeVisible();
    expect(button()).toBeEnabled();
  });

  it("keeps the local answer when cloud fails", async () => {
    const api = fakeApi();
    vi.mocked(api.chat)
      .mockResolvedValueOnce(answer)
      .mockRejectedValueOnce(new ApiError("policy_blocked"));
    const { user } = await ask(api);
    await user.click(button()!);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Your local answer is kept.",
    );
    expect(screen.getByText(answer.answer)).toBeVisible();
    expect(button()).toBeEnabled();
  });

  it("is disabled with a setup link when no cloud is configured", async () => {
    const api = fakeApi();
    vi.mocked(api.health).mockResolvedValue({ ...health, mode: "real" });
    await ask(api);
    expect(button()).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Set up cloud in Settings" }),
    ).toBeVisible();
  });
});

describe("Analytics in the sidebar", () => {
  it("opens as its own page, links to privacy settings and returns to chat", async () => {
    const { user } = await ask();
    await user.click(screen.getByRole("button", { name: "Analytics" }));
    expect(screen.getByRole("heading", { name: "Analytics" })).toBeVisible();
    expect(screen.getByText(answer.answer)).not.toBeVisible();
    await user.click(
      await screen.findByRole("button", { name: "Open privacy settings" }),
    );
    expect(
      screen.getByRole("tab", { name: "Privacy & storage" }),
    ).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByRole("tab", { name: "Analytics" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Close settings" }));
    await user.click(screen.getByRole("button", { name: "Back to chat" }));
    expect(screen.getByText(answer.answer)).toBeVisible();
  });

  it("counts user escalations and says they saved nothing", async () => {
    const api = fakeApi();
    vi.mocked(api.getTelemetry).mockResolvedValue({
      ...defaultTelemetry,
      enabled: true,
      tokens: {
        local_requests: 1,
        local_input_tokens: 10,
        local_output_tokens: 5,
        local_requests_without_counts: 0,
        local_requests_escalated_by_user: 2,
        cloud_requests: 2,
        cloud_input_tokens: 20,
        cloud_output_tokens: 9,
        cloud_requests_without_counts: 0,
      },
    });
    const { user } = await ask(api);
    await user.click(screen.getByRole("button", { name: "Analytics" }));
    expect(await screen.findByText("Escalated by you")).toBeVisible();
    expect(
      screen.getByText(/2 local answers you escalated to cloud left out/),
    ).toBeVisible();
  });
});
