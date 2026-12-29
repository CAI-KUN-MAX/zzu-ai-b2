const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');

function load(rel) {
  const code = ts.transpileModule(fs.readFileSync(path.join(__dirname, rel), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  }).outputText;
  const api = {};
  vm.runInNewContext(code, { exports: api, Set, Error });
  return api;
}

test('jobs category note sits outside the horizontal category scroller', () => {
  const source = fs.readFileSync(path.join(__dirname, '../src/components/JobDirectory.tsx'), 'utf8');
  const block = source.slice(source.indexOf('jobs-categories'), source.indexOf('jobs-categories') + 900);
  assert.match(source, /jobs-count-note/);
  assert.doesNotMatch(block, /jobs-count-note/);
  const css = fs.readFileSync(path.join(__dirname, '../src/styles/job-directory.css'), 'utf8');
  assert.match(css, /\.jobs-categories button\s*\{[^}]*flex:\s*0 0 auto/s);
  assert.match(css, /jobs-categories-wrap|jobs-scroll-hint|linear-gradient/);
});

test('score labels distinguish estimated and final composite scores', () => {
  const api = load('../src/components/results/analysis.ts');
  assert.equal(api.scoreCaption({ score_kind: 'estimated', analysis_status: 'pending' }), '预估分');
  assert.equal(api.scoreCaption({ score_kind: 'final', analysis_status: 'succeeded' }), '综合匹配度');
});

test('growth metric cards use theme tokens instead of hardcoded white', () => {
  const source = fs.readFileSync(path.join(__dirname, '../src/components/GrowthPage.tsx'), 'utf8');
  assert.doesNotMatch(source, /bg-white\/80/);
  assert.match(source, /去开始练习/);
  assert.match(source, /growth-metric/);
});

test('result ranking sorts completed batches after applying retry overrides', () => {
  const source = fs.readFileSync(path.join(__dirname, '../src/components/JobResultPage.tsx'), 'utf8');
  assert.match(source, /if \(task\?\.status === "succeeded"\) ordered\.sort\(\(a, b\) => b\.score - a\.score\)/);
});
