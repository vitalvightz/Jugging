import { expect, test } from "@playwright/test";
import { mockAthlete, PRIMARY, todayFor } from "./request-journeys";
import fixtures from "./fixtures/rehab-today.json";

const video = { key: "boxing-stance-1", sport: "boxing", category: "Stance matchups",
  video_id: "uTDuPumQWVQ", start_s: 20, end_s: 35 };
const watch = { title: "Southpaw vs orthodox outside angle", is_recovery_day: false,
  insight: "The outside step opens a line for the rear hand and can move the boxer away from the other rear hand.",
  objective: null, instructions: ["Watch where the southpaw’s front foot lands before the straight punch."], video };

test("Home and Today share the locked film, play with sound, and retain the text when playback fails", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await mockAthlete(page, baseURL!);

  let unlocked = false;
  let unavailable = false;
  let playerRequests = 0;
  await page.route("**/api/today", route => {
    const view = todayFor(PRIMARY);
    return route.fulfill({ json: { ...view, today: {
      ...view.today, daily_watch: watch, daily_watch_unlocked: unlocked,
      watch_activities: { tactical_watch: watch },
      ...(!unlocked ? { decision_tier: "not_checked_in", recommendation_state: "not_checked_in" } : {}),
    } } });
  });
  await page.route("https://i.ytimg.com/**", route => route.fulfill({ status: 204 }));
  await page.route("https://www.youtube.com/iframe_api", route => {
    playerRequests += 1;
    return route.fulfill({ contentType: "text/javascript", body: `
      window.YT = { PlayerState: { PLAYING: 1, PAUSED: 2, ENDED: 0 }, Player: function (target, options) {
        const frame = document.createElement('iframe');
        Object.assign(frame.dataset, {host: options.host, start: options.playerVars.start, end: options.playerVars.end});
        target.replaceWith(frame);
        let firstPlay = true;
        frame.dataset.muted = 'true';
        this.mute = () => { frame.dataset.muted = 'true'; };
        this.unMute = () => { frame.dataset.muted = 'false'; };
        this.playVideo = () => {
          if (firstPlay) {
            firstPlay = false;
            options.events.onAutoplayBlocked({ target: this });
          } else {
            options.events.onStateChange({ data: 1, target: this });
          }
        };
        this.getCurrentTime = () => options.playerVars.start;
        this.destroy = () => frame.remove();
        queueMicrotask(() => options.events[${unavailable ? "'onError'" : "'onReady'"}]({ target: this }));
      }};
      window.onYouTubeIframeAPIReady();
    ` });
  });

  await page.goto("/");
  await page.getByRole("link", { name: "Tactical Watch Check in" }).click();
  await expect(page.locator("#today-checkin")).toBeVisible();
  await expect(page.getByRole("button", { name: "Open today's Watch" })).toHaveCount(0);
  expect(playerRequests).toBe(0);

  unlocked = true;
  await page.goto("/");
  await page.getByRole("button", { name: "Tactical Watch Film study" }).click();
  const film = page.getByRole("dialog", { name: "Tactical Watch" });
  await expect(film.getByRole("heading", { name: watch.title })).toBeVisible();
  await expect(film.getByText("0:20–0:35")).toBeVisible();
  await expect(film.getByRole("link", { name: "Watch on YouTube" }))
    .toHaveAttribute("href", "https://www.youtube.com/watch?v=uTDuPumQWVQ&t=20s");
  await expect(film.locator("iframe")).toHaveCount(0);
  expect(playerRequests).toBe(0);
  await film.getByRole("button", { name: "Watch key moment" }).click();
  const frame = film.locator("iframe");
  await expect(frame).toHaveAttribute("data-host", "https://www.youtube-nocookie.com");
  await expect(frame).toHaveAttribute("data-start", "20");
  await expect(frame).toHaveAttribute("data-end", "35");
  await expect(frame).toHaveAttribute("data-muted", "false");
  await expect(film.getByRole("button", { name: "Sound on" })).toHaveAttribute("aria-pressed", "true");
  await film.getByRole("button", { name: "Play", exact: true }).click();
  await expect(film.getByRole("button", { name: "Pause", exact: true })).toBeEnabled();
  await film.getByRole("button", { name: "Sound on" }).click();
  await expect(frame).toHaveAttribute("data-muted", "true");
  await film.getByRole("button", { name: "Sound off" }).click();
  await expect(frame).toHaveAttribute("data-muted", "false");

  unavailable = true;
  await page.goto("/today");
  await page.getByRole("button", { name: "Open today's Watch" }).click();
  await expect(film.getByRole("heading", { name: watch.title })).toBeVisible();
  await film.getByRole("button", { name: "Watch key moment" }).click();
  await expect(film.getByText("Video unavailable. You can still read the lesson below.")).toBeVisible();
  await expect(film.getByText(watch.instructions[0])).toBeVisible();
  await expect(film.getByText(watch.insight)).toBeVisible();
  await expect(film.getByRole("button", { name: "Preview today’s session" })).toBeVisible();
});

test("the film fits mobile and desktop in both themes", async ({ page, baseURL }, testInfo) => {
  await mockAthlete(page, baseURL!);
  let theme: "light" | "dark" = "dark";
  await page.route("**/api/me", route => route.fulfill({ json: {
    ...fixtures.chest.profile,
    profile: { ...fixtures.chest.profile.profile, full_name: PRIMARY.name,
      appearance_mode: theme, private_trial_ack_at: "2026-10-01T12:00:00Z" },
  } }));
  await page.route("**/api/today", route => {
    const view = todayFor(PRIMARY);
    const lesson = { ...watch, objective: "Spot the outside step before the punch." };
    return route.fulfill({ json: { ...view, today: { ...view.today, daily_watch: lesson, daily_watch_unlocked: true } } });
  });
  // Use the local ringside artwork for review captures. Production uses the
  // thumbnail for the selected video. No YouTube traffic leaves this test.
  await page.route("https://i.ytimg.com/**", route => route.fulfill({ path: "public/brand/ringside.webp" }));

  for (const mode of ["dark", "light"] as const) {
    theme = mode;
    await page.emulateMedia({ reducedMotion: "reduce", colorScheme: mode });
    for (const [device, width, height] of [["mobile", 390, 844], ["desktop", 1366, 960]] as const) {
      await page.setViewportSize({ width, height });
      await page.goto("/today");
      await page.getByRole("button", { name: "Open today's Watch" }).click();
      const film = page.getByRole("dialog", { name: "Tactical Watch" });
      await expect(film.getByRole("heading", { name: watch.title })).toBeVisible();
      await expect(page.locator("html")).toHaveAttribute("data-theme", mode);
      const thumbnail = film.locator("img.ex-demo-thumb");
      const play = film.getByRole("button", { name: "Watch key moment" });
      const glyph = play.locator(".ex-demo-play-glyph");
      const mission = film.getByRole("heading", { name: "Your mission" });
      const timestamp = film.getByText("0:20–0:35");
      const preview = film.getByRole("button", { name: "Preview today’s session" });
      await thumbnail.evaluate((image: HTMLImageElement) => image.decode());
      await expect(glyph).toHaveCSS("animation-name", "none");
      const gold = await timestamp.evaluate(element => getComputedStyle(element).color);
      await expect(mission).toHaveCSS("color", gold);
      await expect(mission.locator("..")).toHaveCSS("border-inline-start-color", gold);
      await expect(timestamp).toHaveCSS("border-radius", "999px");

      if (device === "desktop") {
        await page.emulateMedia({ reducedMotion: "no-preference", colorScheme: mode });
        await expect(glyph).toHaveCSS("animation-name", /play-ring/);
        await play.hover();
        await expect(thumbnail).toHaveCSS("transform", "matrix(1.03, 0, 0, 1.03, 0, 0)");
        await page.mouse.move(0, 0);
        await page.emulateMedia({ reducedMotion: "reduce", colorScheme: mode });
      }

      expect(await film.evaluate(element => element.scrollWidth - element.clientWidth)).toBeLessThanOrEqual(1);
      const [missionBox, previewBox] = await Promise.all([mission.locator("..").boundingBox(), preview.boundingBox()]);
      expect(previewBox!.y - (missionBox!.y + missionBox!.height)).toBeLessThanOrEqual(24);
      await expect(preview).toBeInViewport({ ratio: 1 });
      const name = `tactical-watch-${device}-${mode}.jpg`;
      const path = testInfo.outputPath(name);
      await page.screenshot({ path, quality: 82, animations: "disabled" });
      await testInfo.attach(name, { path, contentType: "image/jpeg" });
    }
  }
});
