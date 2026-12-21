"use client";

import Link from "next/link";
import { BarChart3, Target, TrendingUp, Zap } from "lucide-react";
import { PageTitle } from "@/components/layout/PageTitle";

const strategies = [
  {
    id: "support-resistance",
    title: "Support & Resistance",
    description: "Calculate key S1-S3 / R1-R3 levels and daily Pivot Points for any stock. Identify buy zones (near support) and sell zones (near resistance).",
    icon: Target,
    cost: "Free",
    href: "/strategies/support-resistance",
  },
  {
    id: "cyclical",
    title: "Cyclical Patterns",
    description: "Discover monthly seasonality, day-of-week patterns, and sector rotation cycles. Find which months a stock historically rallies or dips.",
    icon: BarChart3,
    cost: "Free",
    href: "/strategies/cyclical",
  },
  {
    id: "momentum",
    title: "Momentum & Breakout",
    description: "Use the Scanner to find stocks with gap ups, volume spikes, and breakouts. Then run AI analysis on the top picks.",
    icon: Zap,
    cost: "Free (scan) + API (analysis)",
    href: "/scanner",
  },
  {
    id: "ai-analysis",
    title: "AI Multi-Agent Analysis",
    description: "Full 10-agent AI pipeline: technicals, fundamentals, news, sentiment, bull/bear debate, risk assessment. Gets you entry/SL/target.",
    icon: TrendingUp,
    cost: "Paid (the Analyze page shows your recent cost)",
    href: "/analysis",
  },
];

export default function StrategiesHub() {
  return (
    <div className="space-y-6 p-4 md:p-6">
      <div>
        <PageTitle>Strategies</PageTitle>
        <p className="text-sm text-muted-foreground">Pick a strategy to analyze stocks. Free strategies use only historical price data — no API cost.</p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {strategies.map((strategy) => (
          <Link key={strategy.id} href={strategy.href} className="group flex items-start gap-4 rounded-lg border bg-card p-5 transition-colors hover:border-primary">
            <strategy.icon className="mt-0.5 size-6 shrink-0 text-primary transition-transform duration-300 ease-out-expo group-hover:scale-125" aria-hidden />
            <span>
              <span className="block text-lg font-semibold transition-[font-stretch] duration-300 ease-out-expo group-hover:font-stretch-[112%]">{strategy.title}</span>
              <span className="mt-1 block text-muted-foreground">{strategy.description}</span>
              <span className={`mt-2 block text-sm font-medium ${strategy.cost === "Free" ? "text-gain" : "text-caution"}`}>{strategy.cost}</span>
            </span>
          </Link>
        ))}
      </div>
    </div>
  );
}
