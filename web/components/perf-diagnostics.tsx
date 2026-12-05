"use client";

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import { useAppSession } from "@/components/auth-provider";

import {
  applyPerfQueryFlag,
  isPerfDiagnosticsEnabled,
  PERF_TOGGLE_EVENT,
  setPerfDiagnosticsEnabled,
} from "@/lib/perf-diagnostics";

// The recorder and its panel load only on devices that switched diagnostics on.
const PerfRecorder = dynamic(() => import("./perf-diagnostics-recorder").then(module => module.PerfRecorder), { ssr: false });

function usePerfEnabled(): boolean {
  const [enabled, setEnabled] = useState(false);
  useEffect(() => {
    const sync = () => setEnabled(isPerfDiagnosticsEnabled());
    applyPerfQueryFlag(window.location.search);
    sync();
    window.addEventListener(PERF_TOGGLE_EVENT, sync);
    return () => window.removeEventListener(PERF_TOGGLE_EVENT, sync);
  }, []);
  return enabled;
}

/** The recorder and the Settings switch share the same account permission. */
export function PerfDiagnostics({
  placement = "recorder",
}: Readonly<{ placement?: "recorder" | "settings" }> = {}) {
  const { me, session } = useAppSession();
  if (!session || !(me?.speed_report_allowed || me?.effective_admin)) return null;

  return placement === "settings" ? <PerfDiagnosticsToggle /> : <ActivePerfDiagnostics />;
}

function ActivePerfDiagnostics() {
  return usePerfEnabled() ? <PerfRecorder /> : null;
}

/** Settings switch: the installed iPhone app has no address bar for `?perf=1`. */
function PerfDiagnosticsToggle() {
  const enabled = usePerfEnabled();
  return (
    <button type="button" className="action-utility" aria-pressed={enabled} onClick={() => setPerfDiagnosticsEnabled(!enabled)}>
      {enabled ? "Speed report: on" : "Speed report: off"}
    </button>
  );
}
