const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');

const sourcePath = path.join(__dirname, '../src/lib/jobPreview.ts');
const code = ts.transpileModule(fs.readFileSync(sourcePath, 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
}).outputText;
const api = {};
vm.runInNewContext(code, { exports: api, Math, Set, Map });

function job(overrides) {
  return {
    job_id: 'id',
    title: '工程师',
    company: '公司',
    cities: ['北京'],
    category: '计算机',
    education: '本科',
    application_status: 'open',
    ...overrides,
  };
}

function catalogue() {
  const categories = ['计算机', '电子机械', '化工材料', '生物医药', '经管财会', '文法教育', '土木建筑', '农林环境', '艺术设计', '外语传播'];
  return categories.flatMap((category, categoryIndex) =>
    Array.from({ length: 6 }, (_, index) => job({
      job_id: `${category}-${index}`,
      title: `${category}岗位${index}`,
      company: `${category}公司${index}`,
      category,
      application_status: index === 5 ? 'unverified' : 'open',
    })).concat(job({
      job_id: `${category}-closed`,
      title: `${category}已关闭`,
      company: `${category}关闭公司`,
      category,
      application_status: 'closed',
    }))
  );
}

test('preview pool keeps only open jobs with usable titles and companies', () => {
  const jobs = [
    job({ job_id: 'open', title: '前端开发', company: '甲' }),
    job({ job_id: 'unverified', application_status: 'unverified' }),
    job({ job_id: 'closed', application_status: 'closed' }),
    job({ job_id: 'blank-title', title: '   ' }),
    job({ job_id: 'blank-company', company: '' }),
  ];
  const preview = api.selectJobPreview(jobs, { seed: 1, size: 9 });
  assert.deepEqual(Array.from(preview.jobs, (item) => item.job_id), ['open']);
  assert.equal(preview.count, 3);
  assert.equal(preview.categories, 1);
});

test('homepage preview returns nine jobs by default and never invents extras', () => {
  assert.equal(api.PREVIEW_SIZE, 9);
  const preview = api.selectJobPreview(catalogue(), { seed: 7 });
  assert.equal(preview.jobs.length, 9);
  assert.equal(new Set(preview.jobs.map((item) => item.job_id)).size, 9);
  assert.equal(preview.count, 50);
  assert.equal(preview.categories, 10);

  const small = api.selectJobPreview([
    job({ job_id: 'a', company: '甲' }),
    job({ job_id: 'b', company: '乙', category: '电子机械' }),
  ], { seed: 3 });
  assert.equal(small.jobs.length, 2);
});

test('the same seed keeps a stable preview while another seed changes the sample', () => {
  const jobs = catalogue();
  const first = api.selectJobPreview(jobs, { seed: 11 }).jobs.map((item) => item.job_id);
  const again = api.selectJobPreview(jobs, { seed: 11 }).jobs.map((item) => item.job_id);
  assert.deepEqual(first, again);

  const samples = new Set(
    Array.from({ length: 12 }, (_, index) => api.selectJobPreview(jobs, { seed: index + 1 }).jobs.map((item) => item.job_id).join(','))
  );
  assert.ok(samples.size >= 8, `expected varied samples, got ${samples.size}`);
});

test('preview sampling spreads categories and companies instead of catalogue order', () => {
  const jobs = catalogue();
  const preview = api.selectJobPreview(jobs, { seed: 21, size: 9 });
  const companies = new Set(preview.jobs.map((item) => item.company));
  const categories = new Set(preview.jobs.map((item) => item.category));
  assert.equal(companies.size, 9);
  assert.ok(categories.size >= 8, `expected category spread, got ${categories.size}`);
  assert.ok(preview.jobs.every((item) => item.application_status === 'open'));

  const orderedOpen = jobs.filter((item) => item.application_status === 'open').slice(0, 9).map((item) => item.job_id);
  assert.notDeepEqual(preview.jobs.map((item) => item.job_id), orderedOpen);
});
