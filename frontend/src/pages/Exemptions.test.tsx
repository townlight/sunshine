import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, afterEach } from "vitest";
import Exemptions from "./Exemptions";

describe("Exemptions — Add Rule dialog trigger", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("renders a single non-nested Add Rule button that opens the dialog", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((url: string) => {
        if (url.includes("/exemptions/rules")) {
          return Promise.resolve({ ok: true, json: () => Promise.resolve([]) });
        }
        if (url.includes("/exemptions/dashboard")) {
          return Promise.resolve({
            ok: true,
            json: () =>
              Promise.resolve({
                total_flags: 0,
                by_status: {},
                by_category: {},
                acceptance_rate: 0,
                total_rules: 0,
                active_rules: 0,
              }),
          });
        }
        return Promise.resolve({ ok: false, status: 500, statusText: "Unexpected URL" });
      })
    );

    const { container } = render(<Exemptions token="test-token" />);

    const addRuleButtons = await screen.findAllByRole("button", { name: /^add rule$/i });
    expect(addRuleButtons).toHaveLength(1);
    expect(container.querySelector("button button")).toBeNull();

    await userEvent.click(addRuleButtons[0]);
    expect(await screen.findByText("Add Exemption Rule")).toBeInTheDocument();
  });
});
