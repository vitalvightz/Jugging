import { RequireAuth } from "@/components/auth-guard";
import { VelocityLiveChat } from "@/components/velocity-live-chat";

export default function Page() {
  return <RequireAuth adminOnly><VelocityLiveChat /></RequireAuth>;
}
