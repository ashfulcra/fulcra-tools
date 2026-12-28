// @vitest-environment node
import {readFileSync} from "node:fs";
import {test, expect} from "vitest";

// Vite leaves lazy chunks as import() calls. They run in Node but fail
// inside a packaged Chrome MV3 service worker, including before ingest.
test.each(["background", "relayless/v1Http"])("%s uses static worker imports", path => {
  const source = readFileSync(new URL("../src/" + path + ".ts", import.meta.url), "utf8");
  expect(source).not.toMatch(/await\s+import\s*\(/);
});
