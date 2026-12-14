"use client";

import { TabHub } from "@/components/layout/TabHub";
import PerformancePage from "../performance/page";
import SignalsPage from "../signals/page";
import VerdictCalibrationPage from "../verdict-calibration/page";
import ConfidenceCalibrationPage from "../confidence-calibration/page";
import ShadowTradesPage from "../shadow-trades/page";
import InsightsPage from "../insights/page";

export default function ScorecardHub() {
  return (
    <TabHub
      title="Scorecard"
      subtitle="How well do the signals, verdicts and confidence numbers actually work?"
      tabs={[
    { id: "strategies", label: "Strategy performance", content: <PerformancePage /> },
    { id: "signals", label: "Signals", content: <SignalsPage /> },
    { id: "verdicts", label: "Verdict calibration", content: <VerdictCalibrationPage /> },
    { id: "confidence", label: "Confidence calibration", content: <ConfidenceCalibrationPage /> },
    { id: "shadow", label: "Shadow trades", content: <ShadowTradesPage /> },
    { id: "insights", label: "Learning insights", content: <InsightsPage /> },
      ]}
    />
  );
}
