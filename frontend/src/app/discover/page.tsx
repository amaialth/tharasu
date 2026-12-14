"use client";

import { TabHub } from "@/components/layout/TabHub";
import RecommendationsPage from "../recommendations/page";
import ScannerPage from "../scanner/page";
import StrategiesHub from "../strategies/page";
import NewsPage from "../news/page";

export default function DiscoverHub() {
  return (
    <TabHub
      title="Discover"
      subtitle="Find ideas: ranked picks, the market scanner, strategy tools and news."
      tabs={[
    { id: "picks", label: "Top Picks", content: <RecommendationsPage /> },
    { id: "scan", label: "Market Scan", content: <ScannerPage /> },
    { id: "strategies", label: "Strategies", content: <StrategiesHub /> },
    { id: "news", label: "News", content: <NewsPage /> },
      ]}
    />
  );
}
