import test from "node:test";
import assert from "node:assert/strict";

import {
  getServerShellSurface,
  getShellSurface,
  isAuthSurfaceRoute,
  shouldShowBrandTopbar,
} from "./app-surface";

const AUTH_ROUTES = ["/login", "/signup", "/forgot-password", "/reset-password"];

test("starting choices use a focused entry surface before and after hydration", () => {
  assert.equal(getShellSurface("/get-started", false), "entry");
  assert.equal(getShellSurface("/get-started", true), "entry");
  assert.equal(getServerShellSurface("/get-started"), "entry");
  assert.equal(shouldShowBrandTopbar("/get-started", false), false);
});

test("auth routes are identified as auth-surface routes", () => {
  for (const route of AUTH_ROUTES) {
    assert.equal(isAuthSurfaceRoute(route), true, `${route} should be an auth route`);
  }
});

test("the homepage and workspace routes are not auth-surface routes", () => {
  assert.equal(isAuthSurfaceRoute("/"), false);
  assert.equal(isAuthSurfaceRoute("/plans"), false);
  assert.equal(isAuthSurfaceRoute("/today"), false);
  assert.equal(isAuthSurfaceRoute("/admin"), false);
});

test("auth routes always resolve to the brand surface, logged in or out", () => {
  for (const route of AUTH_ROUTES) {
    assert.equal(getShellSurface(route, false), "brand", `${route} logged out`);
    // Signed-in visitors are redirected off auth pages, so we never want the
    // workspace chrome to flash in behind the form.
    assert.equal(getShellSurface(route, true), "brand", `${route} logged in`);
  }
});

test("the homepage is brand when logged out and workspace when signed in", () => {
  assert.equal(getShellSurface("/", false), "brand");
  assert.equal(getShellSurface("/", true), "workspace");
});

test("the public top bar stays on the homepage but off focused auth screens", () => {
  assert.equal(shouldShowBrandTopbar("/", false), true);
  assert.equal(shouldShowBrandTopbar("/", true), false);

  for (const route of AUTH_ROUTES) {
    assert.equal(shouldShowBrandTopbar(route, false), false, `${route} should not duplicate auth actions`);
  }
});

test("workspace routes resolve to the workspace surface", () => {
  assert.equal(getShellSurface("/plans", true), "workspace");
  assert.equal(getShellSurface("/plans", false), "workspace");
  assert.equal(getShellSurface("/today", true), "workspace");
});

test("the server commits the brand surface for every public entry route", () => {
  assert.equal(getServerShellSurface("/"), "brand", "/ should start without workspace chrome");
  for (const route of AUTH_ROUTES) {
    assert.equal(getServerShellSurface(route), "brand", `${route} should be SSR brand`);
  }
});

test("the server defers workspace routes to the client (returns null)", () => {
  assert.equal(getServerShellSurface("/plans"), null);
  assert.equal(getServerShellSurface(null), null);
  assert.equal(getServerShellSurface(undefined), null);
});

test("the coaches page is a public brand page, with the brand top bar when logged out", () => {
  assert.equal(getShellSurface("/coaches", false), "brand");
  // Signed-in visitors see the same public page, without workspace chrome.
  assert.equal(getShellSurface("/coaches", true), "brand");
  assert.equal(shouldShowBrandTopbar("/coaches", false), true);
  assert.equal(getServerShellSurface("/coaches"), "brand");
});

test("the fighters page is public, signed in or out", () => {
  assert.equal(getShellSurface("/fighters", false), "brand");
  assert.equal(getShellSurface("/fighters", true), "brand");
  assert.equal(shouldShowBrandTopbar("/fighters", false), true);
  assert.equal(getServerShellSurface("/fighters"), "brand");
});
