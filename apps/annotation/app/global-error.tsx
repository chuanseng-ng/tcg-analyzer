"use client";

import "@/styles/tokens.css";
import "@/styles/globals.css";

import { Crashed } from "./Recovery";

/**
 * Root-layout error boundary for the internal annotation tool.
 * Replaces the root layout when it throws, so it renders its own document shell.
 */
// eslint-disable-next-line @typescript-eslint/no-unused-vars -- handed over by Next, deliberately unread
export default function GlobalError(_props: {
  readonly error: Error & { digest?: string };
  readonly reset: () => void;
}) {
  return (
    <html lang="en">
      <head>
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <title>TCG Annotation Tool</title>
      </head>
      <body>
        <Crashed />
      </body>
    </html>
  );
}
