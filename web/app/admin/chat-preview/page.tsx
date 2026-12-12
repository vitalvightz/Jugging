import { RequireAuth } from "@/components/auth-guard";
import { VelocityChatPreview } from "@/components/velocity-chat-preview";

export default function Page() {
  return (
    <RequireAuth adminOnly>
      <VelocityChatPreview />
    </RequireAuth>
  );
}
