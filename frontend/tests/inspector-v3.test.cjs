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

test('similarity labels follow numeric ranges, including 14-31 scores', () => {
  const api = load('../src/components/results/analysis.ts');
  assert.equal(api.similarityLabel(0.31), '较低');
  assert.equal(api.similarityLabel(31), '较低');
  assert.equal(api.similarityLabel(14), '很低');
  assert.notEqual(api.similarityLabel(0.31), '很高');
  assert.notEqual(api.similarityLabel(31), '很高');
});

test('theme bootstrap is an external script so CSP script-src self can run it', () => {
  const html = fs.readFileSync(path.join(__dirname, '../index.html'), 'utf8');
  assert.match(html, /<script src="\/theme-init\.js"><\/script>/);
  assert.doesNotMatch(html, /<script>\s*\/\/ Select the initial palette/);
  const boot = fs.readFileSync(path.join(__dirname, '../public/theme-init.js'), 'utf8');
  assert.match(boot, /offer\.theme/);
});

test('nginx relaxes read-only polling and keeps CSP on hashed assets', () => {
  const conf = fs.readFileSync(path.join(__dirname, '../../deploy/nginx.conf'), 'utf8');
  assert.match(conf, /zone=poll_limit:10m rate=600r\/m/);
  assert.match(conf, /script-src 'self'/);
  assert.match(conf, /location \/assets\/ \{[\s\S]*Content-Security-Policy/);
});
