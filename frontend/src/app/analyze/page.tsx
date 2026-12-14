"use client";

import { TabHub } from "@/components/layout/TabHub";
import AnalysisPage from "../analysis/page";
import ChartsPage from "../charts/page";

export default function AnalyzeHub() {
  return (
    <TabHub
      title="Analyze"
      subtitle="Look at one stock: the AI analysis (paid) and charts."
      tabs={[
    { id: "deep", label: "Deep Analysis", content: <AnalysisPage /> },
    { id: "charts", label: "Charts", content: <ChartsPage /> },
      ]}
    />
  );
}
