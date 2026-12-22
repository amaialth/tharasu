import { APP_NAME } from "@/lib/brand";
import { CommandCenter } from "@/components/command-center/CommandCenter";

export const metadata = { title: `Mission control, ${APP_NAME}` };

export default function CommandCenterPage() {
  return <CommandCenter />;
}
