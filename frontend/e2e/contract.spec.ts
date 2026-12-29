import { test, expect } from "@playwright/test";
import { createServer } from "vite";
import react from "@vitejs/plugin-react";
import ingest from "../src/mock/ingest.json" with { type: "json" };
import catalogue from "../src/mock/jobs.json" with { type: "json" };

test("接口模式下身份重试、重复上传、解析轮询及失败任务重建", async ({ page }, testInfo) => {
  // An isolated Vite instance has no proxy or .env inputs. All API traffic terminates in Playwright.
  const server = await createServer({
    configFile: false,
    envFile: false,
    cacheDir: testInfo.outputPath("vite"),
    plugins: [react()],
    define: { "import.meta.env.VITE_USE_MOCK": '"false"', "import.meta.env.VITE_API_BASE": '""' },
    server: { host: "127.0.0.1", port: 5179, strictPort: true, hmr: false },
  });
  try {
    await server.listen();
    const origin = "http://127.0.0.1:5179";
    let connected = false;
    let removed = false;
    let uploads = 0;
    let polls = 0;
    const submitted: unknown[] = [];
    const unexpected: string[] = [];
    const resume = ingest.items[0];
    await page.route(origin + "/api/**", async route => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      if (request.method() === "POST" && request.headers()["x-csrf-token"] !== "fixture") {
        unexpected.push("missing CSRF token");
      }
      switch (path) {
        case "/api/auth/me":
          if (!connected) return route.fulfill({ status: 503, json: { detail: "offline" } });
          return route.fulfill({
            headers: { "Set-Cookie": "resume_csrf=fixture; Path=/" },
            json: { authenticated: false, user: null },
          });
        case "/api/history":
          return route.fulfill({ json: { items: removed ? [] : [{
            id: "record1", kind: "resume", title: "虚构简历", created_at: "2026-01-01", status: "ready",
          }], total: removed ? 0 : 1, page: 1, page_size: 20 } });
        case "/api/history/resume/record1/remove":
          removed = true;
          return route.fulfill({ json: { removed } });
        case "/api/growth":
          return route.fulfill({ json: { interview_count: 3, reports: [], goal: "auto",
            achievements: [], latest_score: 86, latest_change: null } });
        case "/api/growth/practices":
          return route.fulfill({ json: { items: [] } });
        case "/api/jobs":
          return route.fulfill({ json: { total: catalogue.jobs.length, items: catalogue.jobs,
            catalogue_version: catalogue.catalogue_version, page: 1, page_size: 100 } });
        case "/api/resumes/batch":
          if (++uploads === 1) return route.fulfill({ status: 422, json: { detail: "上传失败，请重试" } });
          return route.fulfill({ status: 202, json: { task_id: "parse" } });
        case "/api/tasks/parse":
          return route.fulfill({ json: ++polls === 1
            ? { ...ingest, status: "running", stage: "解析中", progress: 20, items: [] }
            : { ...ingest, stage: "解析完成", items: [resume] } });
        case "/api/job-recommendations":
          submitted.push(request.postDataJSON());
          return route.fulfill({ status: 202, json: { task_id: "match-" + submitted.length } });
        case "/api/job-matches/match-1":
          return route.fulfill({ json: { status: "failed", stage: "匹配失败", progress: 0,
            error: "请重新匹配", error_code: "TASK_INTERRUPTED", items: [] } });
        case "/api/job-matches/match-2":
          return route.fulfill({ json: { status: "succeeded", stage: "匹配完成", progress: 100,
            error: null, error_code: null, items: [] } });
        default:
          unexpected.push(path);
          return route.abort();
      }
    });
    const button = (name: string) => page.getByRole("button", { name, exact: true });
    await page.goto(origin);
    await expect(button("重新连接")).toBeVisible();
    connected = true;
    await button("重新连接").click();
    await page.getByLabel("选择简历文件").setInputFiles({
      name: resume.name, mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 fixture"),
    });
    await expect(page.getByRole("alert")).toContainText("上传失败");
    await button("重试上传").click();
    await expect(page.getByText("正在解析简历…")).toBeVisible();
    await button("为我推荐岗位").click();
    await expect(page.getByRole("alert")).toContainText("请重新匹配");
    await button("用同一份简历重新匹配").click();
    await expect(page.getByRole("heading", { name: "暂时没有匹配的岗位" })).toBeVisible();
    expect(submitted).toEqual([{ resume_id: resume.resume_id }, { resume_id: resume.resume_id }]);
    expect(uploads).toBe(2);
    expect(polls).toBe(2);
    await button("历史记录").click();
    await button("从历史移除虚构简历").click();
    await button("取消").click();
    expect(removed).toBe(false);
    await button("从历史移除虚构简历").click();
    await button("确认移除").click();
    await expect(page.getByText(/这里还没有/)).toBeVisible();
    await expect(button("我的成长中心")).toHaveCount(0);
    await button("成长中心").click();
    await expect(page.getByText(/最近评分：86/)).toBeVisible();
    await page.goBack();
    await expect(button("刷新记录")).toBeVisible();
    expect(unexpected).toEqual([]);
  } finally {
    await server.close();
  }
});
