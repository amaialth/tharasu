"use client";

import { TabHub } from "@/components/layout/TabHub";
import { CommandCenter } from "@/components/command-center/CommandCenter";
import { LivePipeline } from "@/components/paper/LivePipeline";
import MemoryAdminPage from "../memory-admin/page";

export default function AgentsHub() {
  return (
    <TabHub
      title="Agents"
      subtitle="Watch the agents work, run the swarm, and manage what they remember."
      tabs={[
        { id: "pipeline", label: "Live pipeline", content: <LivePipeline /> },
        { id: "mission", label: "Mission control", content: <CommandCenter /> },
        { id: "memory", label: "Memory", content: <MemoryAdminPage /> },
      ]}
    />
  );
}
