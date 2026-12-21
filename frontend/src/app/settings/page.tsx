"use client";

import { useEffect, useState } from "react";
import { getConfig } from "@/lib/api";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { LLMSettings } from "@/components/settings/LLMSettings";
import { FeedSwitch } from "@/components/settings/FeedSwitch";
import { GrowwSettings } from "@/components/settings/GrowwSettings";
import { UpstoxSettings } from "@/components/settings/UpstoxSettings";
import { ThemeToggle } from "@/components/theme/ThemeToggle";
import { statusColors } from "@/lib/status-colors";
import { costLabel, useAnalysisCost } from "@/lib/useAnalysisCost";
import { PageTitle } from "@/components/layout/PageTitle";

// GET /api/config → backend/app.py get_config(): a whitelisted slice of DEFAULT_CONFIG.
// The money limits are read with `?.` below, so they're typed nullable.
interface SystemConfig {
  llm_provider: string;
  deep_think_llm: string;
  quick_think_llm: string;
  market: string;
  default_exchange: string;
  trading_style: string;
  max_debate_rounds: number;
  max_risk_discuss_rounds: number;
  dry_run: boolean;
  order_execution_enabled: boolean;
  max_position_value: number | null;
  max_loss_per_trade: number | null;
  max_daily_loss: number | null;
  max_open_positions: number;
  // Limits the paper stock book actually enforces (backend/paper_rules.py).
  paper_limits?: {
    account_capital: number;
    max_position_pct: number;
    min_cash_pct: number;
    max_orders_per_day: number;
    max_drawdown_pct: number;
    min_price_inr: number;
    max_one_share_inr: number;
    allow_short: boolean;
  } | null;
}

export default function SettingsPage() {
  const [config, setConfig] = useState<SystemConfig | null>(null);
  const measuredCost = costLabel(useAnalysisCost());

  useEffect(() => {
    getConfig().then((data) => setConfig(data as SystemConfig)).catch(() => {});
  }, []);

  if (!config) {
    return <div className="p-6"><p className="text-muted-foreground">Loading settings...</p></div>;
  }

  const sections = [
    {
      title: "LLM Configuration",
      items: [
        { label: "Provider", value: config.llm_provider, badge: true },
        { label: "Deep Think Model", value: config.deep_think_llm },
        { label: "Quick Think Model", value: config.quick_think_llm },
      ],
    },
    {
      title: "Market Settings",
      items: [
        { label: "Market", value: config.market, badge: true },
        { label: "Exchange", value: config.default_exchange },
        { label: "Trading Style", value: config.trading_style, badge: true },
      ],
    },
    {
      title: "Analysis Settings",
      items: [
        { label: "Max Debate Rounds", value: config.max_debate_rounds },
        { label: "Max Risk Discussion Rounds", value: config.max_risk_discuss_rounds },
      ],
    },
    {
      title: "Live-order limits (not in use: order execution is off)",
      items: [
        { label: "Dry Run", value: config.dry_run ? "Enabled" : "Disabled", badge: true },
        { label: "Order Execution", value: config.order_execution_enabled ? "Enabled" : "Disabled", badge: true },
        { label: "Max Position Value", value: `₹${config.max_position_value?.toLocaleString()}` },
        { label: "Max Loss Per Trade", value: `₹${config.max_loss_per_trade?.toLocaleString()}` },
        { label: "Max Daily Loss", value: `₹${config.max_daily_loss?.toLocaleString()}` },
        { label: "Max Open Positions", value: config.max_open_positions },
      ],
    },
    ...(config.paper_limits
      ? [
          {
            title: "Paper stock book limits (enforced)",
            items: [
              { label: "Paper account", value: `₹${config.paper_limits.account_capital.toLocaleString("en-IN")}` },
              { label: "Max per stock", value: `${config.paper_limits.max_position_pct}% of the account` },
              { label: "Max price of one share", value: `₹${config.paper_limits.max_one_share_inr.toLocaleString("en-IN")}` },
              { label: "Min share price", value: `₹${config.paper_limits.min_price_inr}` },
              { label: "Cash kept aside", value: `${config.paper_limits.min_cash_pct}%` },
              { label: "Max new trades a day", value: config.paper_limits.max_orders_per_day },
              { label: "Pause after a drawdown of", value: `${config.paper_limits.max_drawdown_pct}%` },
              { label: "Shorting", value: config.paper_limits.allow_short ? "Allowed" : "Off", badge: true },
            ],
          },
        ]
      : []),
  ];

  return (
    <div className="space-y-6 p-4 md:p-6">
      <div>
        <PageTitle>Settings</PageTitle>
        <p className="text-sm text-muted-foreground">Manage API keys, LLM provider, and view current configuration</p>
      </div>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-lg">Appearance</CardTitle>
          <CardDescription>Choose light, dark, or system theme. Preference is saved automatically.</CardDescription>
        </CardHeader>
        <CardContent>
          <ThemeToggle />
        </CardContent>
      </Card>

      {/* Unified Models & Keys — provider chips + inline keys + set-default */}
      <LLMSettings />

      {/* Which broker feeds live prices: one click, restarts the node */}
      <FeedSwitch />

      {/* Upstox read-only token for live paper-trading prices */}
      <UpstoxSettings />

      {/* Groww API key and secret for the optional Groww price feed */}
      <GrowwSettings />

      <div>
        <h2 className="text-lg font-semibold">System Configuration</h2>
        <p className="text-xs text-muted-foreground">Runtime settings loaded from default_config.py</p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {sections.map((section) => (
          <Card key={section.title}>
            <CardHeader className="pb-3">
              <CardTitle className="text-lg">{section.title}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {section.items.map((item) => (
                <div key={item.label} className="flex items-center justify-between">
                  <span className="text-sm text-muted-foreground">{item.label}</span>
                  {item.badge ? (
                    <Badge variant="outline">{String(item.value)}</Badge>
                  ) : (
                    <span className="text-sm font-medium font-sans">{String(item.value)}</span>
                  )}
                </div>
              ))}
            </CardContent>
          </Card>
        ))}
      </div>

      {/* API Cost Guide */}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-lg">API Cost Guide</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <p className="text-sm text-muted-foreground">
            Each AI analysis runs ~15-17 LLM calls. The cost depends on which models you use.
            Your current setup uses <strong>{config.quick_think_llm}</strong> for the analysts and debates and{" "}
            <strong>{config.deep_think_llm}</strong> for research and the final decision ({config.llm_provider}).
            {measuredCost ? ` Your recent analyses cost ${measuredCost}.` : " The table below is a guide; the Analyze page shows what your runs actually cost once you have run one."}
          </p>

          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b">
                  <th className="text-left py-2">Model</th>
                  <th className="text-right py-2">Input Cost</th>
                  <th className="text-right py-2">Output Cost</th>
                  <th className="text-right py-2">Per Analysis</th>
                  <th className="text-right py-2">Speed</th>
                </tr>
              </thead>
              <tbody className="text-muted-foreground">
                <tr className="border-b">
                  <td className="py-2 font-medium text-foreground">Claude Haiku 4.5 + Sonnet</td>
                  <td className="text-right">$0.80/M + $3/M</td>
                  <td className="text-right">$4/M + $15/M</td>
                  <td className="text-right font-medium text-gain">Rs.15-25</td>
                  <td className="text-right">1-3 min</td>
                </tr>
                <tr className="border-b">
                  <td className="py-2">Claude Sonnet only</td>
                  <td className="text-right">$3/M</td>
                  <td className="text-right">$15/M</td>
                  <td className="text-right">Rs.70-100</td>
                  <td className="text-right">3-5 min</td>
                </tr>
                <tr className="border-b">
                  <td className="py-2">GPT-4o mini (cheapest)</td>
                  <td className="text-right">$0.15/M</td>
                  <td className="text-right">$0.60/M</td>
                  <td className="text-right font-medium text-gain">Rs.4-8</td>
                  <td className="text-right">1-2 min</td>
                </tr>
                <tr className="border-b">
                  <td className="py-2">GPT-4o</td>
                  <td className="text-right">$2.50/M</td>
                  <td className="text-right">$10/M</td>
                  <td className="text-right">Rs.50-75</td>
                  <td className="text-right">3-5 min</td>
                </tr>
                <tr className="border-b">
                  <td className="py-2">Gemini 2.0 Flash (cheapest)</td>
                  <td className="text-right">$0.10/M</td>
                  <td className="text-right">$0.40/M</td>
                  <td className="text-right font-medium text-gain">Rs.3-5</td>
                  <td className="text-right">1-2 min</td>
                </tr>
                <tr>
                  <td className="py-2 font-medium text-foreground">Ollama (local models)</td>
                  <td className="text-right">Free</td>
                  <td className="text-right">Free</td>
                  <td className="text-right font-medium text-gain">Rs.0</td>
                  <td className="text-right">Varies (local GPU/CPU)</td>
                </tr>
                <tr>
                  <td className="py-2">OpenRouter</td>
                  <td className="text-right">Varies by model</td>
                  <td className="text-right">Varies by model</td>
                  <td className="text-right">Check OpenRouter billing</td>
                  <td className="text-right">Varies by model</td>
                </tr>
              </tbody>
            </table>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div className={`p-3 rounded-lg ${statusColors.bullish}`}>
              <p className="text-xs font-medium">FREE Features (no API cost)</p>
              <ul className="text-xs mt-1 space-y-0.5 opacity-90">
                <li>Support/Resistance levels</li>
                <li>Pivot Points</li>
                <li>Monthly Seasonality</li>
                <li>Day-of-Week patterns</li>
                <li>Sector Rotation</li>
                <li>Seasonal Backtest</li>
                <li>Market Scanner (Gap/Volume/Breakout)</li>
                <li>Charts</li>
              </ul>
            </div>
            <div className={`p-3 rounded-lg ${statusColors.caution}`}>
              <p className="text-xs font-medium">Paid Features (API cost)</p>
              <ul className="text-xs mt-1 space-y-0.5 opacity-90">
                <li>AI Analysis ({measuredCost ?? "see the Analyze page"})</li>
                <li>AI Backtest (about one analysis per date)</li>
              </ul>
            </div>
            <div className={`p-3 rounded-lg ${statusColors.info}`}>
              <p className="text-xs font-medium">How to Switch Provider</p>
              <p className="text-xs mt-1 opacity-90">
                Pick a provider in Models &amp; Keys at the top of this page, add its key and press Set as default. The choice is saved in the app&apos;s database and overrides <code className="bg-blue-500/10 px-1 rounded">.env</code>.
              </p>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
