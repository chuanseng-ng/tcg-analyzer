import { render, screen } from "@testing-library/react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import ErrorPage from "@/app/error";
import GlobalError from "@/app/global-error";

const SECRET = "NEXT_PUBLIC_API_BASE_URL is not an absolute URL";
const DIGEST = "9876543210";

function crash(): Error & { digest?: string } {
  const error: Error & { digest?: string } = new Error(SECRET);
  error.digest = DIGEST;
  return error;
}

describe("annotation route error boundary", () => {
  it("renders a safe recovery heading and links back to the work list", () => {
    render(<ErrorPage error={crash()} reset={vi.fn()} />);

    expect(
      screen.getByRole("heading", { name: "This annotation view could not be shown." }),
    ).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("This annotation view could not be shown.");
    expect(screen.getByRole("link", { name: "Back to the work list" })).toHaveAttribute(
      "href",
      "/",
    );
  });

  it("never exposes raw exception text or Next digests", () => {
    const { container } = render(<ErrorPage error={crash()} reset={vi.fn()} />);

    expect(container.textContent).not.toContain(SECRET);
    expect(container.textContent).not.toContain(DIGEST);
    expect(container.innerHTML).not.toContain(DIGEST);
  });
});

describe("annotation root error boundary", () => {
  const markup = () => renderToStaticMarkup(<GlobalError error={crash()} reset={vi.fn()} />);

  it("renders a full document shell with viewport metadata and safe copy", () => {
    const html = markup();

    expect(html).toMatch(/^<html lang="en"><head>.*<\/head><body>/);
    expect(html).toContain('<meta name="viewport" content="width=device-width, initial-scale=1"');
    expect(html).toContain("<title>TCG Annotation Tool</title>");
    expect(html).toContain('role="alert"');
    expect(html).toContain("This annotation view could not be shown.");
    expect(html).toContain('href="/"');
    expect(html).not.toContain(SECRET);
    expect(html).not.toContain(DIGEST);
  });
});
