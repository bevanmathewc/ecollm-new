import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it } from "vitest";
import { App } from "../src/App";
import { applyTheme, storedTheme } from "../src/theme";
import { fakeApi } from "./fixtures";

beforeEach(() => {
  document.cookie = "ecolm_theme=; Max-Age=0; Path=/";
  applyTheme(storedTheme());
});

it("starts light, toggles dark and remembers the choice", async () => {
  const first = render(<App api={fakeApi()} />);
  const user = userEvent.setup();
  // The workspace remounts once the session check finishes.
  await screen.findByText("Mock broker connected");
  const toggle = await screen.findByRole("button", { name: "Dark mode" });
  expect(document.documentElement.dataset.theme).toBe("light");
  await user.click(toggle);
  expect(document.documentElement.dataset.theme).toBe("dark");
  expect(storedTheme()).toBe("dark");
  first.unmount();
  render(<App api={fakeApi()} />);
  await screen.findByText("Mock broker connected");
  const again = await screen.findByRole("button", { name: "Dark mode" });
  expect(again).toHaveAttribute("aria-pressed", "true");
  await user.click(again);
  expect(storedTheme()).toBe("light");
});

it("ignores an unknown stored value", () => {
  document.cookie = "ecolm_theme=%E0%A4%A; Path=/";
  expect(storedTheme()).toBe("light");
});
