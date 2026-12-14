"use client";

import { TabHub } from "@/components/layout/TabHub";
import { CommandCenter } from "@/components/command-center/CommandCenter";
import { LivePipeline } from "@/components/paper/LivePipeline";
import { TraceContent } from "@/components/trace/TraceContent";
import MemoryAdminPage from "../memory-admin/page";

export default function AgentsHub() {
  return (
    <TabHub
      title="Agents"
      subtitle="Watch the agents work, run the swarm, and manage what they remember."
      tabs={[
        { id: "pipeline", label: "Live pipeline", content: <LivePipeline /> },
        { id: "trace", label: "Live trace", content: <TraceContent /> },
        { id: "mission", label: "Mission control", content: <CommandCenter /> },
        { id: "memory", label: "Memory", content: <MemoryAdminPage /> },
      ]}
    />
  );
}
