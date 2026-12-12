import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AuthView } from "./auth-view";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("AuthView", () => {
  it("checks the password length before creating an account", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    render(<AuthView />);
    fireEvent.click(screen.getAllByRole("button", { name: "Create account" })[0]);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "a@example.com" } });
    fireEvent.change(screen.getByLabelText(/Password/), { target: { value: "short" } });
    fireEvent.submit(screen.getByLabelText("Email").closest("form")!);
    expect(screen.getByRole("alert").textContent).toMatch(/at least 8 characters/);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shows the server's message when sign-in fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: "Invalid email or password." }), { status: 401 }),
      ),
    );
    render(<AuthView notice="Your session expired. Please sign in again." />);
    expect(screen.getByText(/session expired/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "a@example.com" } });
    fireEvent.change(screen.getByLabelText(/Password/), { target: { value: "wrong-password" } });
    fireEvent.submit(screen.getByLabelText("Email").closest("form")!);
    expect((await screen.findByRole("alert")).textContent).toBe("Invalid email or password.");
  });
});
