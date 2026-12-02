"use client";

import { RequireAuth } from "@/components/auth-guard";
import { FightIQPracticeScreen } from "@/components/fight-iq-practice";

export default function FightIQPage() {
  return (
    <RequireAuth>
      <FightIQPracticeScreen />
    </RequireAuth>
  );
}
