import { Container } from "@/components/Container";

import styles from "./recovery.module.css";

/**
 * Recovery screen shared by `error.tsx`, `global-error.tsx`, and `not-found.tsx`
 * in the internal annotation tool.
 *
 * Uses plain anchors (`<a>`) intentionally so recovering from a route crash
 * forces a full document load and clears Next's error boundary state.
 */
export function Recovery({
  heading,
  body,
  href,
  action,
  alert = false,
}: {
  readonly heading: string;
  readonly body: string;
  readonly href: "/";
  readonly action: string;
  /** Announce crashes via `role="alert"`; leave 404 unannounced. */
  readonly alert?: boolean;
}) {
  return (
    <>
      <header>
        <Container>
          <p className={styles.brand}>
            {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- a full load resets the boundary */}
            <a className={styles.brandLink} href="/">
              TCG Annotation Tool
            </a>
          </p>
        </Container>
      </header>

      <main>
        <Container>
          <div className={styles.page}>
            <div className={styles.gate} role={alert ? "alert" : undefined}>
              <h1 className={styles.heading}>{heading}</h1>
              <p className={styles.body}>{body}</p>
              <div className={styles.actions}>
                <a className={styles.action} href={href}>
                  {action}
                </a>
              </div>
            </div>
          </div>
        </Container>
      </main>
    </>
  );
}

/** Shared crash copy for both route and root error boundaries. */
export function Crashed() {
  return (
    <Recovery
      heading="This annotation view could not be shown."
      body={
        "Something went wrong before the screen could be drawn. Return to the work list to " +
        "reload a fresh view."
      }
      href="/"
      action="Back to the work list"
      alert
    />
  );
}
