import { expect, test, type Page } from "@playwright/test";

function button(page: Page, name: string) {
  return page.getByRole("button", { name, exact: true });
}

async function upload(page: Page) {
  // Mock mode only uses the file name. No real résumé data is included.
  await page.getByLabel("选择简历文件").setInputFiles({
    name: "练习简历.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 mock"),
  });
  await expect(button(page, "为我推荐岗位")).toBeEnabled();
}

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("演示数据", { exact: true })).toBeVisible();
});

test("推荐排序、对比、诊断、刷新恢复与五轮面试", async ({ page }) => {
  await upload(page);
  await button(page, "为我推荐岗位").click();
  const ranking = page.getByRole("list", { name: "按匹配分从高到低排序" });
  await expect(ranking.getByRole("button")).toHaveCount(6);
  await expect(ranking.getByRole("button").first()).toHaveAccessibleName(/第 1 名，前端开发工程师，88 分/);

  await page.reload();
  await expect(ranking.getByRole("button")).toHaveCount(6);
  await button(page, "岗位对比").click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await page.getByRole("tab", { name: "岗位详情" }).click();
  await expect(page.getByRole("tabpanel")).toContainText("岗位职责");
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tabpanel", { name: "简历诊断" })).toContainText("技术栈完全命中");

  await button(page, "开始模拟面试").click();
  await expect(page.locator("nav:visible [aria-current=page]")).toHaveText("模拟面试");
  await button(page, "开始第 1 轮").click();
  const answer = page.getByRole("textbox", { name: "你的回答" });
  const progress = page.getByRole("progressbar", { name: "面试进度" });
  for (let n = 1; n <= 5; n++) {
    await expect(progress).toHaveAttribute("aria-valuenow", String(n - 1));
    await expect(answer).toHaveValue("");
    await expect(page.locator("nav:visible")).toHaveCount(0);
    await answer.fill("太短");
    await expect(button(page, "提交回答")).toBeDisabled();
    await answer.fill("第" + n + "轮，我先和后端确认字段类型，再使用模拟数据验证错误处理，最后通过联调确认。");
    await answer.press("Control+Enter");
    await expect(progress).toHaveAttribute("aria-valuenow", String(n));
    if (n === 1) {
      await button(page, "返回结果").click();
      await button(page, "开始模拟面试").click();
      await button(page, "查看第 1 轮反馈").click();
      await expect(dialog).toContainText("先和后端确认字段类型");
      await page.keyboard.press("Escape");
      await expect(dialog).toHaveCount(0);
    }
  }
  await expect(page.getByRole("heading", { name: "本次练习完成" })).toBeVisible();
  await expect(button(page, "再练一遍")).toBeVisible();
  await expect(page.locator("nav:visible [aria-current=page]")).toHaveText("模拟面试");
});

test("演示账号与游客的简历互不覆盖", async ({ page }) => {
  await upload(page);
  await button(page, "登录").click();
  const dialog = page.getByRole("dialog");
  await dialog.locator('input[name="username"]').fill("demo_user");
  await dialog.locator('input[name="password"]').fill("demo_only");
  await dialog.locator('button[type="submit"]').click();
  await button(page, "账号菜单").click();
  await expect(page.getByText("demo_user", { exact: true })).toBeVisible();
  await expect(page.getByText("练习简历.pdf")).toHaveCount(0);
  await button(page, "退出登录").click();
  await dialog.getByRole("button", { name: /退出/ }).click();
  await expect(button(page, "登录")).toBeVisible();
  await expect(page.getByText("练习简历.pdf")).toBeVisible();
});

test("手机端文件校验、切换主题与刷新恢复", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.getByLabel("选择简历文件").setInputFiles({
    name: "简历.txt", mimeType: "text/plain", buffer: Buffer.from("test"),
  });
  await expect(page.getByRole("alert")).toContainText("仅支持");
  await button(page, "切换外观").click();
  await button(page, "深色").click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await upload(page);
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(button(page, "为我推荐岗位")).toBeEnabled();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
});

test("自主选岗、搜索、草稿和历史记录", async ({ page }) => {
  await button(page, "自主选岗").click();
  const search = page.getByRole("searchbox");
  await search.fill("字节跳动");
  const job = button(page, "前端开发工程师，字节跳动");
  await job.click();
  await expect(job).toHaveAttribute("aria-pressed", "true");
  await page.reload();
  await expect(job).toHaveAttribute("aria-pressed", "true");
  await page.getByLabel("选择简历文件").setInputFiles({
    name: "选岗.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 mock"),
  });
  await button(page, "开始匹配").click();
  await expect(page.getByRole("button", { name: /第 1 名，前端开发工程师/ })).toBeVisible();
  await button(page, "历史记录").click();
  await page.getByRole("button", { name: /自主选岗.*选岗.pdf/ }).click();
  await expect(page.getByRole("button", { name: /第 1 名，前端开发工程师/ })).toBeVisible();
  await page.goBack();
  await button(page, "清空记录").click();
  await button(page, "确认清空").click();
  await expect(page.getByRole("heading", { name: "还没有匹配记录" })).toBeVisible();
});

test("选岗列表以岗位标题开头，首页速览仍保留方向图标", async ({ page }) => {
  await expect(page.locator(".preview-item .job-glyph").first()).toBeVisible();
  await button(page, "自主选岗").click();
  const list = page.locator(".jobs-list");
  await expect(list.locator(".job-row").first()).toBeVisible();
  await expect(list.locator(".job-glyph")).toHaveCount(0);
  await expect(list.locator(".job-summary strong").first()).toBeVisible();

  const job = button(page, "前端开发工程师，字节跳动");
  await job.click();
  await expect(job).toHaveAttribute("aria-pressed", "true");
  await job.click();
  await expect(job).toHaveAttribute("aria-pressed", "false");

  await page.getByRole("button", { name: "查看 前端开发工程师 的岗位详情" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText("前端开发工程师");
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);

  await page.getByRole("button", { name: "计算机 5" }).click();
  await expect(page.getByText("找到 5 个岗位")).toBeVisible();
  await expect(list.locator(".job-glyph")).toHaveCount(0);
});

test("首次移除后刷新不会恢复简历", async ({ page }) => {
  await upload(page);
  await button(page, "移除简历").click();
  await button(page, "移除").click();
  await expect(button(page, "移除简历")).toHaveCount(0);
  await page.reload();
  await expect(page.getByLabel("选择简历文件")).toBeAttached();
  await expect(page.getByText("练习简历.pdf")).toHaveCount(0);
});

for (const [width, height] of [[360,800], [390,844], [430,932], [768,1024], [1366,768], [1920,1080]]) {
  test(`首页和岗位库双主题布局 ${width}x${height}`, async ({ page }) => {
    await page.setViewportSize({width, height});
    for (const colorScheme of ["light", "dark"] as const) {
      await page.emulateMedia({colorScheme});
      for (const route of ["/", "/#jobs"]) {
        await page.goto(route);
        await expect(page.locator("html")).toHaveAttribute("data-theme", colorScheme);
        await expect(page.locator("main")).toBeVisible();
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      }
    }
  });
}

test("提前结束只展示已保存的轮次", async ({ page }) => {
  await upload(page);
  await button(page, "为我推荐岗位").click();
  await button(page, "开始模拟面试").click();
  await button(page, "开始第 1 轮").click();
  await page.getByRole("textbox", { name: "你的回答" }).fill("我先核对接口数据格式，使用模拟数据测试错误处理，再联调验证结果。");
  await button(page, "提交回答").click();
  await button(page, "提前结束").click();
  await button(page, "继续面试").click();
  await button(page, "提前结束").click();
  await button(page, "确认结束").click();
  await expect(page.getByText(/已提前结束/)).toBeVisible();
  await expect(page.getByText(/共 1 轮/)).toBeVisible();
  await expect(button(page, "提交回答")).toHaveCount(0);
});
