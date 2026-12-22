"use client";

import { TabHub } from "@/components/layout/TabHub";
import SimulationPage from "../simulation/page";
import BacktestPage from "../backtest/page";
import { IntradayPanel } from "@/components/paper/IntradayPanel";
import { NautilusBacktests } from "@/components/paper/NautilusBacktests";
import { PnlHeatmap } from "@/components/paper/PnlHeatmap";
import { SwingPaperBook } from "@/components/paper/SwingPaperBook";

export default function PaperHub() {
  return (
    <TabHub
      title="Paper Trading"
      subtitle="Practice with paper money. Real orders are only possible if you arm Live mode on the Intraday tab."
      tabs={[
        { id: "book", label: "Stock book", content: <SimulationPage /> },
        { id: "intraday", label: "Intraday: futures, equity, options", content: <IntradayPanel /> },
        { id: "pnl", label: "P&L heat map", content: <PnlHeatmap /> },
        { id: "swing", label: "Swing paper test", content: <SwingPaperBook /> },
        { id: "backtests", label: "Strategy backtests", content: <NautilusBacktests /> },
        { id: "ai", label: "AI backtest (paid)", content: <BacktestPage /> },
      ]}
    />
  );
}
