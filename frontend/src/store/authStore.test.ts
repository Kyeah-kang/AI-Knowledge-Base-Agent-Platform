import { afterEach, expect, it, vi } from "vitest";

async function restoredStore(hasToken: boolean, admin: boolean) {
  const values = new Map<string, string>([
    ["user_info", JSON.stringify({ id: 1, username: "demo", is_admin: admin })],
  ]);
  if (hasToken) values.set("access_token", "test-access");
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => values.get(key) ?? null,
    removeItem: (key: string) => values.delete(key),
  });
  return (await import("./authStore")).useAuthStore;
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetModules();
});

it("restores the admin flag before the first route check and clears it on logout", async () => {
  const store = await restoredStore(true, true);
  expect(store.getState()).toMatchObject({ isAuthenticated: true, isAdmin: true });
  store.getState().logout();
  expect(store.getState()).toMatchObject({ isAuthenticated: false, isAdmin: false, user: null });
});

it("keeps a signed-in member out of admin navigation", async () => {
  const store = await restoredStore(true, false);
  expect(store.getState()).toMatchObject({ isAuthenticated: true, isAdmin: false });
});

it("does not restore a stale profile without an access token", async () => {
  const store = await restoredStore(false, true);
  expect(store.getState()).toMatchObject({ isAuthenticated: false, isAdmin: false, user: null });
});
