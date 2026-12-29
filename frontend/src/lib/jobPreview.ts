import type { Job } from "../types";

/** 首页速览一次展示的岗位数：桌面三列三行。 */
export const PREVIEW_SIZE = 9;

export interface JobPreview {
  jobs: Job[];
  count: number;
  categories: number;
}

interface PreviewOptions {
  size?: number;
  seed?: number;
  random?: () => number;
}

function usableText(value: string | undefined) {
  return Boolean(value && value.trim());
}

/** 速览只展示开放且标题、公司可读的岗位，关闭、待核验和空白占位不进入抽样池。 */
export function isPreviewJob(job: Pick<Job, "application_status" | "title" | "company">) {
  return job.application_status === "open" && usableText(job.title) && usableText(job.company)
    && !/社招|资深|总监|首席|高级经理|\bsenior\b/i.test(job.title);
}

function createRng(seed: number) {
  let state = seed >>> 0;
  return () => {
    state += 0x6D2B79F5;
    let next = Math.imul(state ^ (state >>> 15), 1 | state);
    next ^= next + Math.imul(next ^ (next >>> 7), 61 | next);
    return ((next ^ (next >>> 14)) >>> 0) / 4294967296;
  };
}

function shuffle<T>(items: T[], random: () => number) {
  const copy = items.slice();
  for (let index = copy.length - 1; index > 0; index -= 1) {
    const swap = Math.floor(random() * (index + 1));
    [copy[index], copy[swap]] = [copy[swap], copy[index]];
  }
  return copy;
}

function takeJob(pool: Job[], usedCompanies: Set<string>, preferNewCompany: boolean) {
  const index = pool.findIndex((job) => !preferNewCompany || !usedCompanies.has(job.company));
  if (index < 0) return null;
  return pool.splice(index, 1)[0];
}

function samplePreviewJobs(jobs: Job[], size: number, random: () => number) {
  const grouped = new Map<string, Job[]>();
  jobs.forEach((job) => {
    const list = grouped.get(job.category) ?? [];
    list.push(job);
    grouped.set(job.category, list);
  });

  const categories = shuffle([...grouped.keys()], random);
  categories.forEach((category) => grouped.set(category, shuffle(grouped.get(category) ?? [], random)));

  const picked: Job[] = [];
  const usedCompanies = new Set<string>();
  let progressed = true;
  while (picked.length < size && progressed) {
    progressed = false;
    for (const category of categories) {
      if (picked.length >= size) break;
      const pool = grouped.get(category) ?? [];
      const job = takeJob(pool, usedCompanies, true) ?? takeJob(pool, usedCompanies, false);
      if (!job) continue;
      picked.push(job);
      usedCompanies.add(job.company);
      progressed = true;
    }
  }
  return picked;
}

export function selectJobPreview(jobs: Job[], options: PreviewOptions = {}): JobPreview {
  const open = jobs.filter((job) => job.application_status === "open");
  const pool = open.filter(isPreviewJob);
  const size = options.size ?? PREVIEW_SIZE;
  const random = options.random ?? (options.seed == null ? Math.random : createRng(options.seed));
  return {
    jobs: samplePreviewJobs(pool, size, random),
    count: open.length,
    categories: new Set(open.map((job) => job.category)).size,
  };
}
