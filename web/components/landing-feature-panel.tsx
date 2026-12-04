"use client";

import type { ReactNode } from "react";

import { useInView } from "@/lib/use-in-view";

export type LandingFeature = { title: string; body: string; icon: ReactNode };

/**
 * A landing panel of three icon-and-text rows under a kicker and heading.
 * Each panel tracks its own visibility so its icons draw in once, when that
 * list is first seen.
 */
export function LandingFeaturePanel({
  id,
  kicker,
  title,
  items,
  index = "02",
  lead,
  className,
}: Readonly<{ id: string; kicker: string; title: string; items: LandingFeature[]; index?: string; lead?: string; className?: string }>) {
  const [listRef, seen] = useInView<HTMLUListElement>({ threshold: 0.4, once: true });
  const headingId = `${id}-heading`;

  return (
    <section className={className ? `public-flex public-reveal ${className}` : "public-flex public-reveal"} aria-labelledby={headingId}>
      <div className="public-section-head" data-index={index}>
        <p className="kicker">{kicker}</p>
        <h2 id={headingId}>{title}</h2>
        {lead ? <p className="public-preview-lead">{lead}</p> : null}
      </div>
      <ul ref={listRef} className="public-flex-list" data-seen={seen === true}>
        {items.map((item) => (
          <li key={item.title} className="public-flex-item">
            <span className="public-flex-icon" aria-hidden="true">
              {item.icon}
            </span>
            <div className="public-flex-copy">
              <h3>{item.title}</h3>
              <p>{item.body}</p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
