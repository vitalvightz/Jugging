import test from "node:test";
import assert from "node:assert/strict";
import { renderToStaticMarkup } from "react-dom/server";
import { NextIntlClientProvider } from "next-intl";

import { JourneyAside, JourneyProgress } from "./onboarding-journey";
import messages from "../messages/en.json";

const render = (node: React.ReactNode) => renderToStaticMarkup(
  <NextIntlClientProvider locale="en" timeZone="Europe/London" messages={messages}>{node}</NextIntlClientProvider>,
);

test("the desktop column marks the current step and earlier steps as done", () => {
  const html = render(<JourneyAside step={2} />);
  assert.match(html, /data-state="done"[^>]*>.*Access code/);
  assert.match(html, /data-state="current" aria-current="step"[^>]*>.*Create account/);
  assert.match(html, /data-state="upcoming"[^>]*>.*Sport and start/);
  assert.equal(html.match(/aria-current="step"/g)?.length, 1);
  assert.match(html, /Built for fight camp\./);
});

test("coaches see coach copy and their own third step", () => {
  const html = render(<JourneyAside step={2} role="coach" />);
  assert.match(html, /Coach every fighter from one screen\./);
  assert.match(html, /Your fighters/);
  assert.doesNotMatch(html, /Sport and start/);
  assert.match(render(<JourneyProgress step={3} role="coach" />), /Step 3 of 3.*Your fighters/);
});
