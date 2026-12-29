import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import NotFound from "@/app/not-found";

describe("annotation not-found page", () => {
  it("renders the not-found heading without alert role and links to the work list", () => {
    render(<NotFound />);

    expect(
      screen.getByRole("heading", { name: "There is nothing at this address." }),
    ).toBeInTheDocument();
    expect(screen.getByRole("main")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the work list" })).toHaveAttribute(
      "href",
      "/",
    );
  });
});
