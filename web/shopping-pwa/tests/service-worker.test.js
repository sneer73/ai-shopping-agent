import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";

const serviceWorkerPath = new URL("../public/service-worker.js", import.meta.url);

async function loadFetchHandler() {
  const source = await readFile(serviceWorkerPath, "utf8");
  const handlers = new Map();
  const context = {
    URL,
    self: {
      location: { origin: "https://shop.example" },
      clients: { claim() {} },
      addEventListener(type, handler) {
        handlers.set(type, handler);
      },
      skipWaiting() {},
    },
    caches: {
      open: async () => ({ addAll: async () => {}, put: async () => {} }),
      keys: async () => [],
      delete: async () => true,
      match: async () => undefined,
    },
    fetch: async () => ({ ok: true, clone() { return this; } }),
  };
  vm.runInNewContext(source, context, { filename: "service-worker.js" });
  return handlers.get("fetch");
}

test("does not intercept or cache its own Service Worker script", async () => {
  const fetchHandler = await loadFetchHandler();
  let respondWithCalled = false;

  fetchHandler({
    request: {
      method: "GET",
      url: "https://shop.example/service-worker.js",
      mode: "same-origin",
    },
    respondWith() {
      respondWithCalled = true;
    },
  });

  assert.equal(respondWithCalled, false);
});
