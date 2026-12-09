import { AgentTrace } from "@/components/trace/AgentTrace";

export const metadata = { title: "Agent Trace — Indian Trading Agent" };

export default function TracePage() {
  return (
    <div className="p-6 space-y-5 max-w-7xl">
      <div>
        <h1 className="text-2xl font-bold">Agent trace</h1>
        <p className="text-sm text-muted-foreground mt-1">
          Watch a paper-trade run happen: the universe scan, the indicators each stock is checked
          against, the FII/DII and concentration adjustments, the scoring, and the gate that decides
          which picks become paper trades. Every number is the one the daily runner uses.
        </p>
      </div>

      <AgentTrace />

      <p className="text-xs text-muted-foreground">
        This is deterministic signal processing, not a language model — the same weights the
        recommender applies. The ten-agent LLM pipeline (bull/bear debate, risk debate) is a
        different run and lives on the Deep Analysis page, one stock at a time.
      </p>
    </div>
  );
}
