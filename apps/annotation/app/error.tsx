"use client";

import { Crashed } from "./Recovery";

/**
 * Route-segment error boundary for the internal annotation tool.
 * Deliberately hides raw exception messages and Next digests from the UI.
 */
// eslint-disable-next-line @typescript-eslint/no-unused-vars -- handed over by Next, deliberately unread
export default function ErrorPage(_props: {
  readonly error: Error & { digest?: string };
  readonly reset: () => void;
}) {
  return <Crashed />;
}
