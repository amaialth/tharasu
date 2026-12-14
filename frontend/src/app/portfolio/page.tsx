"use client";

import { TabHub } from "@/components/layout/TabHub";
import EquityPortfolioAnalysisPage from "../equity-portfolio-analysis/page";
import HistoryPage from "../history/page";

export default function PortfolioHub() {
  return (
    <TabHub
      title="Portfolio"
      subtitle="Your real holdings review and your trade history."
      tabs={[
    { id: "holdings", label: "Holdings review", content: <EquityPortfolioAnalysisPage /> },
    { id: "trades", label: "My Trades", content: <HistoryPage /> },
      ]}
    />
  );
}
