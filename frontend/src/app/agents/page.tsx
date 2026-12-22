"use client";

import { TabHub } from "@/components/layout/TabHub";
import { CommandCenter } from "@/components/command-center/CommandCenter";
import { LivePipeline } from "@/components/paper/LivePipeline";
import { WatcherPanel } from "@/components/agents/WatcherPanel";
import MemoryAdminPage from "../memory-admin/page";

export default function AgentsHub() {
  return (
    <TabHub
      title="Agents"
      subtitle="Watch the agents work, run the swarm, and manage what they remember."
      tabs={[
        { id: "pipeline", label: "Live pipeline", content: <LivePipeline /> },
        { id: "mission", label: "Mission control", content: (
          <div>
            <div className="p-4 md:p-6"><WatcherPanel /></div>
            <CommandCenter />
          </div>
        ) },
        { id: "memory", label: "Memory", content: <MemoryAdminPage /> },
      ]}
    />
  );
}
