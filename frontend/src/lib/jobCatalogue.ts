import type { Job, JobList } from "../types";

const PAGE_SIZE = 100;
const PAGE_CONCURRENCY = 4;
const PAGE_ATTEMPTS = 3;
/** 首页和选岗页共用同一次加载结果，避免短时间内重复拉取整份目录。 */
const CACHE_TTL_MS = 60_000;

type FetchPage = (params: { page: number; page_size: number }) => Promise<JobList>;

let cachedCatalogue: { fetcher: FetchPage; at: number; promise: Promise<JobList> } | null = null;

export function clearJobCatalogueCache() {
  cachedCatalogue = null;
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

function retryable(error: unknown) {
  const status = (error as { status?: number | null } | null)?.status;
  return status == null || status === 429 || status >= 500;
}

async function fetchPageWithRetry(fetcher: FetchPage, page: number): Promise<JobList> {
  let lastError: unknown;
  for (let attempt = 1; attempt <= PAGE_ATTEMPTS; attempt += 1) {
    try {
      return await fetcher({ page, page_size: PAGE_SIZE });
    } catch (error) {
      lastError = error;
      if (attempt === PAGE_ATTEMPTS || !retryable(error)) break;
      await sleep(attempt * 400);
    }
  }
  throw lastError;
}

async function fetchCatalogue(fetcher: FetchPage): Promise<JobList> {
  const first = await fetchPageWithRetry(fetcher, 1);
  const pages = Math.ceil(first.total / PAGE_SIZE);
  const remaining = Array.from({ length: Math.max(0, pages - 1) }, (_, index) => index + 2);
  const results = new Map<number, JobList>();
  let next = 0;
  let failure: unknown = null;

  async function worker() {
    while (!failure && next < remaining.length) {
      const page = remaining[next];
      next += 1;
      try {
        const data = await fetchPageWithRetry(fetcher, page);
        if (data.total !== first.total || data.catalogue_version !== first.catalogue_version) {
          throw new Error("岗位目录已更新，请刷新后重试");
        }
        results.set(page, data);
      } catch (error) {
        failure = error;
      }
    }
  }

  await Promise.all(
    Array.from({ length: Math.min(PAGE_CONCURRENCY, remaining.length) }, worker)
  );
  if (failure) throw failure;

  const items = [...first.items];
  remaining.forEach((page) => items.push(...(results.get(page)?.items ?? [])));
  if (items.length !== first.total || new Set(items.map((job) => job.job_id)).size !== first.total) {
    throw new Error("岗位目录加载不完整，请刷新后重试");
  }
  return { ...first, items };
}

/** Both entry points must use the complete catalogue, never a preview-page count. */
export function loadJobCatalogue(fetcher: FetchPage): Promise<JobList> {
  if (cachedCatalogue && cachedCatalogue.fetcher === fetcher && Date.now() - cachedCatalogue.at < CACHE_TTL_MS) {
    return cachedCatalogue.promise;
  }
  const entry = { fetcher, at: Date.now(), promise: fetchCatalogue(fetcher) };
  cachedCatalogue = entry;
  entry.promise.catch(() => {
    if (cachedCatalogue === entry) cachedCatalogue = null;
  });
  return entry.promise;
}

const CITY_ALIASES: Record<string, string> = {
  中国香港: "香港", 香港特别行政区: "香港", 香港特区: "香港", "hong kong": "香港", hongkong: "香港",
  中国澳门: "澳门", 澳门特别行政区: "澳门", india: "印度", India: "印度",
  Bengaluru: "班加罗尔", Bangalore: "班加罗尔", Philippines: "菲律宾",
  "Metro Manila": "马尼拉", Makati: "马尼拉", "United States": "美国",
  California: "美国", "San Francisco": "旧金山", "Foster City": "福斯特城",
};

const KNOWN_CITIES = [
  "北京", "上海", "天津", "重庆", "石家庄", "南京", "苏州", "杭州", "宁波", "嘉兴",
  "合肥", "福州", "厦门", "南昌", "济南", "青岛", "郑州", "武汉", "长沙", "广州",
  "深圳", "珠海", "东莞", "佛山", "成都", "西安", "香港", "澳门", "台北", "印度",
  "班加罗尔", "菲律宾", "马尼拉", "美国", "旧金山", "全国",
].sort((a, b) => b.length - a.length);

export function normalizeCity(city: string) {
  let text = city.normalize("NFKC").trim();
  text = text.replace(/[（(][^）)]*[）)]/g, "").replace(/等$/, "").trim();
  const alias = CITY_ALIASES[text] || CITY_ALIASES[text.toLowerCase()];
  if (alias) return alias;
  const stripped = text.replace(/(?:特别行政区|壮族自治区|回族自治区|维吾尔自治区|自治区|[市省])$/, "").trim() || text;
  const strippedAlias = CITY_ALIASES[stripped] || CITY_ALIASES[stripped.toLowerCase()];
  if (strippedAlias) return strippedAlias;
  for (const known of KNOWN_CITIES) {
    if (stripped === known || stripped.startsWith(known) || text.startsWith(known)) return known;
  }
  if (text.includes("香港")) return "香港";
  if (text.includes("澳门")) return "澳门";
  if (/(?:路|街|道|巷|号|座|楼|室|区|县)/.test(text)) {
    const hit = KNOWN_CITIES.find((known) => text.includes(known));
    if (hit) return hit;
    return "";
  }
  return stripped;
}

const PROVINCE_CITIES: Record<string, string[]> = {
  北京: ["北京"], 上海: ["上海"], 天津: ["天津"], 重庆: ["重庆"],
  河北: ["石家庄", "沧州", "燕郊", "张家口", "保定"], 山西: ["太原"], 辽宁: ["沈阳", "大连"],
  吉林: ["长春"], 黑龙江: ["哈尔滨"],
  江苏: ["南京", "苏州", "无锡", "盐城", "常州", "南通", "连云港", "扬州"], 浙江: ["杭州", "宁波", "嘉兴", "绍兴", "海宁", "义乌", "湖州"],
  安徽: ["合肥", "滁州"], 福建: ["福州", "厦门"], 江西: ["南昌", "抚州", "九江", "赣州"],
  山东: ["济南", "青岛", "威海", "日照", "东营", "临沂", "菏泽"], 河南: ["郑州"], 湖北: ["武汉", "咸宁", "黄石", "荆门", "天门", "襄阳"], 湖南: ["长沙"],
  广东: ["广州", "深圳", "珠海", "惠州", "东莞", "中山", "江门", "梅州", "佛山"], 广西: ["南宁"], 海南: ["海口", "三亚"],
  四川: ["成都"], 贵州: ["贵阳"], 云南: ["昆明"], 西藏: ["拉萨"], 陕西: ["西安", "咸阳"],
  甘肃: ["兰州", "平凉", "金昌", "白银"], 青海: ["西宁"], 宁夏: ["银川", "固原"], 新疆: ["乌鲁木齐", "哈密"],
  内蒙古: ["呼和浩特", "赤峰"], 香港: ["香港"], 澳门: ["澳门"], 台湾: ["台北"],
};

export function locationGroups(jobs: Pick<Job, "cities">[]) {
  const locations = new Set(jobs.flatMap(jobCities));
  const groups: { label: string; options: { value: string; label: string }[] }[] = [];
  for (const [province, cities] of Object.entries(PROVINCE_CITIES)) {
    const options = cities.filter((city) => locations.has(city)).sort((a, b) => a.localeCompare(b, "zh-CN"))
      .map((city) => ({ value: city, label: city }));
    if (locations.has(province) && !cities.includes(province)) options.unshift({ value: province, label: `${province}全省（地点未细化）` });
    if (options.length) groups.push({ label: province, options });
    locations.delete(province);
    cities.forEach((city) => locations.delete(city));
  }
  const nationwide = [...locations].filter((city) => city.startsWith("全国"));
  if (nationwide.length) groups.unshift({ label: "全国范围", options: nationwide.map((city) => ({ value: city, label: city })) });
  nationwide.forEach((city) => locations.delete(city));
  if (locations.size) groups.push({ label: "海外及其他地点", options: [...locations].sort((a, b) => a.localeCompare(b, "zh-CN")).map((city) => ({ value: city, label: city })) });
  return groups;
}

export function jobCities(job: Pick<Job, "cities">) {
  return [...new Set(job.cities.flatMap((location) => {
    const parts: string[] = [];
    let depth = 0;
    let part = "";
    for (const char of location) {
      if (char === "（" || char === "(") depth += 1;
      if (char === "）" || char === ")") depth = Math.max(0, depth - 1);
      if (depth === 0 && /[/／、,，;；|]/.test(char)) {
        parts.push(part);
        part = "";
      } else part += char;
    }
    parts.push(part);
    return parts.map(normalizeCity).filter(Boolean);
  }))];
}

/** Facet counts apply the search/education/city filters, before selecting a category. */
export function filterJobCatalogue(jobs: Job[], filters: { search: string; education: string; city: string }) {
  const query = filters.search.trim().toLowerCase();
  return jobs.filter((job) =>
    (filters.education === "全部" || job.education === filters.education) &&
    (filters.city === "全部" || jobCities(job).includes(normalizeCity(filters.city))) &&
    [job.title, job.company, job.category, ...job.cities].join(" ").toLowerCase().includes(query)
  );
}
