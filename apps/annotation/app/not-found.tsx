import type { Metadata } from "next";

import { Recovery } from "./Recovery";

export const metadata: Metadata = {
  title: "Not found",
};

/** 404 screen for unknown paths in the internal annotation tool. */
export default function NotFound() {
  return (
    <Recovery
      heading="There is nothing at this address."
      body={
        "No annotation route lives here — the address may have been mistyped or the image " +
        "link may be invalid."
      }
      href="/"
      action="Back to the work list"
    />
  );
}
