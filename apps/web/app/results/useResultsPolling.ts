"use client";

import { useEffect, useState } from "react";

import { currentAnalysis } from "@/lib/analysis-session";
import { isFailed, isTerminal, stepCopy } from "@/lib/analysis-state";
import {
  getGradingCompanies,
  readAnalysis,
  readResults,
  type AnalysisResponse,
  type GradingCompanyResponse,
  type ResultsResponse,
} from "@/lib/api";
import { classifyResultsFailure, type ResultsFailure } from "@/lib/results-errors";

/**
 * The first pause between polls — `/analyze`'s cadence at the gate. Each pause
 * after it doubles, up to the cap; the numbers are `docs/observability.md`'s
 * (#267), and the cap is for a tab left open, not for the request.
 */
const POLL_INTERVAL_MS = 1_000;
const POLL_INTERVAL_CAP_MS = 10_000;
/**
 * How long the screen waits in total before it stops and says so: the run's
 * hard time limit. A row still unfinished past it has been killed or is between
 * retries, and neither is worth a spinner.
 */
const POLL_BUDGET_MS = 120_000;

export type ResultsScreenState =
  | { readonly status: "no_analysis" }
  /** Not finished; `step` is what the analysis is doing, in words. */
  | { readonly status: "working"; readonly step: string }
  /** Polled to the budget and still not finished. A screen state, never §65's (#271). */
  | { readonly status: "stuck" }
  | { readonly status: "failed"; readonly analysis: AnalysisResponse }
  | { readonly status: "unavailable"; readonly failure: ResultsFailure }
  | {
      readonly status: "ready";
      readonly results: ResultsResponse;
      readonly analysis: AnalysisResponse;
      readonly companies: readonly GradingCompanyResponse[];
    };

/**
 * Poll `GET /analyses/{id}` until terminal, then load `GET /analyses/{id}/results`
 * and grading-company display names with abort-safe exponential backoff.
 */
export function useResultsPolling(): {
  readonly state: ResultsScreenState;
  readonly retry: () => void;
} {
  const [state, setState] = useState<ResultsScreenState>({
    status: "working",
    step: "Looking up the analysis.",
  });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    // Read in an effect rather than in `useState`: `sessionStorage` does not
    // exist while Next prerenders this, and a first render that disagreed with
    // the browser's would be a hydration mismatch.
    const analysisId = currentAnalysis();
    if (analysisId === null) {
      setState({ status: "no_analysis" });
      return;
    }

    const controller = new AbortController();
    const { signal } = controller;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const pause = (ms: number) =>
      new Promise<void>((resolve) => {
        timer = setTimeout(resolve, ms);
      });

    setState({ status: "working", step: "Looking up the analysis." });

    // A listing that fails leaves the slugs on screen; it does not hold the
    // figures back.
    const companies = getGradingCompanies(signal).then(
      (listing) => listing.companies,
      (): readonly GradingCompanyResponse[] => [],
    );

    (async () => {
      let analysis = await readAnalysis(analysisId, signal);
      // `waited` is the sum of the pauses, not the clock: what the budget bounds
      // is how long this screen keeps asking, and a request's own duration is
      // the service's to answer for.
      let delay = POLL_INTERVAL_MS;
      let waited = 0;
      while (!isTerminal(analysis.status)) {
        if (waited >= POLL_BUDGET_MS) {
          setState({ status: "stuck" });
          return;
        }
        setState({ status: "working", step: stepCopy(analysis.status) });
        await pause(delay);
        waited += delay;
        delay = Math.min(delay * 2, POLL_INTERVAL_CAP_MS);
        analysis = await readAnalysis(analysisId, signal);
      }
      if (isFailed(analysis.status)) {
        setState({ status: "failed", analysis });
        return;
      }
      setState({ status: "working", step: stepCopy(analysis.status) });
      const results = await readResults(analysisId, signal);
      setState({ status: "ready", results, analysis, companies: await companies });
    })().catch((error: unknown) => {
      if (!signal.aborted) {
        setState({ status: "unavailable", failure: classifyResultsFailure(error) });
      }
    });

    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [attempt]);

  return {
    state,
    retry: () => setAttempt((previous) => previous + 1),
  };
}
