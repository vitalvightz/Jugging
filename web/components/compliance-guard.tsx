"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { LoadingCard } from "@/components/auth-guard";
import { useAppSession } from "@/components/auth-provider";
import { requiresComplianceAcceptance } from "@/lib/compliance";

/**
 * Keeps the intake routes behind age and Terms acceptance.
 *
 * The backend already refuses to save an onboarding draft without them, so this
 * is not the control — it is what turns that refusal into a screen the athlete
 * can act on instead of an error banner.
 */
export function RequireComplianceAcceptance({ children }: Readonly<{ children: React.ReactNode }>) {
  const router = useRouter();
  const { isMeHydrated, me } = useAppSession();
  // An unhydrated `me` is "not known yet", not "not accepted" — redirecting on
  // it would bounce every athlete through the gate on every cold load.
  const mustAccept = isMeHydrated && requiresComplianceAcceptance(me);

  useEffect(() => {
    if (mustAccept) {
      router.replace("/consent");
    }
  }, [mustAccept, router]);

  // Do not mount protected forms while profile compliance is unresolved or the
  // redirect is pending: their effects may start fetching or saving immediately.
  // Same card as RequireAuth, which the gated forms render next, so the load
  // reads as one screen instead of an unstyled line swapping into a card.
  if (!isMeHydrated || mustAccept) return <LoadingCard label="Checking your access" />;
  return <>{children}</>;
}
