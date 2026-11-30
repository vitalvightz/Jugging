"use client";

import { useState, type ComponentProps, type ReactNode } from "react";
import { RegionThumbnail } from "@/components/body-map";
import type { InjuryFlagRecord } from "@/lib/types";
import { InjuryDetailSheet } from "./injury-detail-sheet";
import { RehabHistory, RehabProgressStatus, RehabStageMeter } from "./rehab-progress-status";

export function InjuryDetails({
  area, location, side, lead, context, beforeProgress, decision, coach = false, onOpenChange, inactive, children, ...sheet
}: Pick<ComponentProps<typeof InjuryDetailSheet>, "busy" | "inactive" | "onClose"> & {
  area: string;
  location?: string | null;
  side?: string | null;
  lead: ReactNode;
  context?: ReactNode;
  beforeProgress?: ReactNode;
  decision?: InjuryFlagRecord["rehab_decision"];
  coach?: boolean;
  onOpenChange?: (open: boolean) => void;
  children?: ReactNode;
}) {
  const [checksOpen, setChecksOpen] = useState(false);
  return <InjuryDetailSheet {...sheet} title="Injury details" inactive={inactive || checksOpen}>
    <div className="injury-sheet-body today-injury-details">
      <div>
        <p className="injury-sheet-lead"><RegionThumbnail area={area} location={location} laterality={side} />{lead}</p>
        {context}
      </div>
      {beforeProgress}
      {coach && decision?.outcome === "medical_review" ? <div className="today-injury-guidance" role="note">
        <p><strong>Medical review required</strong></p>
        <p>The athlete should get this injury checked before training.</p>
      </div> : null}
      {decision?.stage && decision.outcome !== "wound_care" && decision.outcome !== "medical_review" ? <>
        <RehabStageMeter decision={decision} coach={coach} />
        <RehabProgressStatus decision={decision} coach={coach} summaryVisible onOpenChange={open => {
          setChecksOpen(open);
          onOpenChange?.(open);
        }} />
      </> : null}
      {decision && (!decision.stage || !decision.progression?.next_transition) ? <RehabHistory decision={decision} /> : null}
      {children}
    </div>
  </InjuryDetailSheet>;
}
