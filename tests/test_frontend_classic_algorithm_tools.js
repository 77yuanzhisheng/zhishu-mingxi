const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const assert = require("node:assert/strict");

const root = path.resolve(__dirname, "..");
const appSource = fs.readFileSync(path.join(root, "frontend", "app.js"), "utf8");
const htmlSource = fs.readFileSync(path.join(root, "frontend", "index.html"), "utf8");

const tools = ["relation-closure", "euler-trail", "bellman-ford", "floyd-warshall"];

test("classic algorithm tools are registered with examples and result renderers", () => {
  tools.forEach((tool) => {
    assert.match(htmlSource, new RegExp(`data-tool-name=["']${tool}["']`));
    assert.match(appSource, new RegExp(`["']${tool}["']\\s*:`));
  });
  assert.match(appSource, /example:\s*["']示例/);
  assert.match(appSource, /renderEulerTrailResult/);
  assert.match(appSource, /renderRelationClosureResult/);
  assert.match(appSource, /renderBellmanFordResult/);
  assert.match(appSource, /renderFloydWarshallResult/);
});
