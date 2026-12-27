const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const ts = require("typescript");
const source = fs.readFileSync(require.resolve("../src/lib/jobMatchStorage.ts"), "utf8");
const {outputText} = ts.transpileModule(source, {compilerOptions: {
  module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020,
}});

function store() {
  const db = new Map();
  const localStorage = {
    getItem: key => db.get(key) ?? null,
    setItem: (key, value) => db.set(key, value),
    removeItem: key => db.delete(key),
  };
  const api = {};
  vm.runInNewContext(outputText, {exports:api, window:{localStorage}});
  return api;
}
function record(id) {
  return { taskId: String(id), resumeId:"r", resumeName:"resume.pdf", resumeStatus:"ready",
    mode:"recommend", jobIds:[], jobIndex:{}, savedAt:Date.now() };
}

test("guest, demo and authenticated history remain separate after clearing", () => {
  const storage = store();
  storage.saveLastMatch(record("legacy"));
  for (const scope of ["demo:guest", "user:alice", "user:bob"]) {
    storage.setStorageScope(scope);
    assert.equal(storage.loadHistory().length, 0);
    storage.rememberMatch(record(scope), []);
  }
  storage.clearHistory();
  assert.equal(storage.loadHistory().length, 0);
  storage.setStorageScope("user:alice");
  assert.equal(storage.loadHistory()[0].taskId, "user:alice");
  storage.setStorageScope("guest");
  assert.equal(storage.loadHistory()[0].taskId, "legacy");
});

test("history removes expired records, deduplicates and caps at ten", () => {
  const storage = store();
  storage.saveLastMatch({...record("expired"), savedAt:Date.now()-86401000});
  assert.equal(storage.loadHistory().length, 0);
  for (let i=0; i<12; i++) storage.rememberMatch(record(i),storage.loadHistory());
  storage.rememberMatch(record(11), storage.loadHistory());
  const items = storage.loadHistory();
  assert.equal(items.length, 10);
  assert.equal(new Set(items.map(item => item.taskId)).size, 10);
  assert.equal(items[0].taskId, "11");
});
