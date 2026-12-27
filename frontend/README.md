# Offer · 简历与岗位匹配

上传一份简历，选择自动推荐或自主选岗，对比岗位、阅读诊断、练习五轮模拟面试。界面使用 React 18、TypeScript、Vite 6、Tailwind CSS 3 和 Lucide 图标。

[设计系统与工程变更](docs/design-system.md) · [浏览器验收](docs/verification.md)

## 本地启动

使用 Node.js 22 或 24，在仓库根目录运行以下命令。

```bash
cd frontend
npm ci
VITE_USE_MOCK=true npm run dev
```

打开 http://localhost:5173/ 。PowerShell 下先执行 `$env:VITE_USE_MOCK="true"`，再运行 `npm run dev`。演示环境使用内置样本和文件名，不会解析真实简历。账号表单只按用户名演示记录切换，不会保存或验证密码，请勿输入真实密码。

默认 `npm run dev` 走真实接口，需要先启动后端。切换模式后重启 Vite。无需提交或创建本地配置文件。

```bash
npm run typecheck
npm run build
npm test
# 没有系统 Chromium 时先执行 npx playwright install chromium
npm run test:e2e
```

## mock / 真实接口切换

配置在 `.env`（首次使用从 `.env.example` 复制）：

| 变量 | 说明 |
| --- | --- |
| `VITE_USE_MOCK` | 只有写 `true` 才用本地 mock 数据离线跑 UI；不写或写其他值都请求真实后端 |
| `VITE_API_BASE` | 默认留空并走同源 `/api`：本地由 Vite 代理，线上由 Nginx HTTPS 代理；生产环境禁止直连 `:8000` |
| `VITE_API_TIMEOUT` | 单次请求超时（ms），默认 80000。需大于后端总超时 75s；实测 GLM-4 单次 15–50s |
| `VITE_API_UPLOAD_TIMEOUT` | 上传 / 批量解析超时（ms），默认 120000 |

默认就请求真实后端；只想离线调 UI 时才把 `VITE_USE_MOCK` 设为 `true`：

```bash
# .env
VITE_USE_MOCK=false
VITE_API_BASE=
```

`vite.config.ts` 里已配 `/api -> http://127.0.0.1:8000` 代理，前后端同源，不依赖后端开 CORS（开了也不冲突）。

## 接口契约

`POST /api/diagnose`，字段与后端 `backend/app/schemas.py` 一一对应。

请求：

```json
{
  "resume_text": "简历全文",
  "jd_text": "JD 全文",
  "options": { "language": "zh-CN", "include_suggestions": true }
}
```

`options` 可省略，后端有默认值。`include_suggestions: false` 时，返回的缺口仍保留，
但 `suggestion` 为空字符串，结果页不会展示改进建议区域。

响应结构见 `src/types.ts` 的 `DiagnoseResponse`。关键字段：

- `overall_score`：0-100 总分
- `level` / `level_label`：等级枚举 + 展示文案（文案由后端下发，前端不自造）
- `dimension_scores[]`：`key / label / score / weight`
- `highlights[]`：`title / evidence / source`
- `gaps[]`：`title / jd_requirement / resume_evidence / suggestion / severity`，其中 `resume_evidence` 可能为 `null`，`suggestion` 可能为空串；按 `high → medium → low` 返回和展示

错误约定：后端可能返回三种形态，前端已统一兼容 ——
FastAPI 默认 `{"detail": "..."}`、422 校验 `{"detail": [{"loc","msg"}]}`、标准错误
`{"error": {"code","message","request_id"}}`。服务端错误会在页面保留 `request_id`，便于按日志排查。

## 已处理的前端健壮性

- 请求超时（AbortController，默认 80s），避免大模型链路卡死无反馈
- 5xx 统一提示「AI 正在思考中，请稍后重试」，并给一键重试，输入内容不丢
- 请求期间进入分阶段 Loading（解析简历 → 匹配要求 → 深度诊断），带已等待秒数
- 响应非 JSON / 空 body / 字段缺失时给出可读提示，不白屏
- `dimension_scores` 等数组缺失时降级为空列表并给出占位文案
- 未知 `level` / `severity` 枚举值落到 medium 样式，不崩
- 提交前校验两段文本不少于 30 字，按钮防重复点击

## 简历筛选（批量）

### 流程

上传文件 → `POST /api/resumes/batch` 拿 `task_id` → 轮询 `GET /api/tasks/{id}` 看解析进度 →
解析成功后 `POST /api/match` 建匹配任务 → 轮询 `GET /api/match/{id}` → 结果表格。

### 六个接口

| 接口 | 说明 |
| --- | --- |
| `POST /api/resumes/batch` | multipart `files[]`（≤20 份），返回 202 `{task_id}` |
| `GET /api/tasks/{task_id}` | 解析进度与逐份状态 `ready / need_review / failed` |
| `GET /api/resumes/{id}/text` | 展开看简历全文 |
| `POST /api/match` | `{jd_text, resume_ids}`，返回 202 `{task_id}` |
| `GET /api/match/{task_id}` | 匹配进度与排序结果，`report` 字段与 `/api/diagnose` 结构一致 |
| `GET /api/match/{id}/export` | 导出 xlsx（P1，mock 下不可用） |

字段定义见 `src/types.ts` 的 `IngestTask` / `MatchTask`；请求统一走 `src/api/http.ts`，
错误体由它归一到 `message`。

### 轮询规则（`src/lib/useTask.ts`）

- 立即拉一次，之后 1s → 2s → 3s 退避，上限 3s
- `succeeded` / `failed` 立即停；组件卸载或切页面用 `AbortController` 掐断
- 10 分钟硬超时，提示「分析时间较长，可稍后刷新查看」
- 连续 3 次请求失败才提示，避免网络抖动刷屏

### 实现要点

- 上传用 `FormData` 且**不设** `Content-Type`，边界交给浏览器，否则必失败
- 单批超过 50MB 或 20 份时按 5 份一批串行提交（`splitIntoBatches`）
- `need_review` 的简历在解析列表里高亮并提示核对；`failed` 的不进入匹配
- 表格行内展开才渲染 `report`，避免一次渲染 20 份明细卡顿
- 老功能与筛选页共用 `components/report/*`（维度条 / 亮点 / 缺口），样式完全一致

## 岗位匹配（简历 → 多个岗位）

主入口。上传一份简历，从后端已核验可投的岗位目录中勾选候选岗位，按匹配度排序。当前不支持自定义岗位。

### 流程

上传简历（复用 `POST /api/resumes/batch`，单文件）→ 轮询解析 →
`POST /api/job-matches` 建任务 → 轮询 `GET /api/job-matches/{id}` →
岗位排序列表 → 点开岗位看命中项、缺口及可用的 AI 报告 → 从任务上下文获取原简历 ID 和 JD 快照 → `InterviewPage` 练五轮。

### 接口

| 接口 | 说明 |
| --- | --- |
| `GET /api/jobs` | 按类别、学历分页筛选，界面区分开放和未核验状态 |
| `POST /api/job-matches` | `{resume_id, job_ids:["岗位ID"]}` → 202 `{task_id}`，最多 50 个岗位 |
| `GET /api/job-matches/{task_id}` | `{status, stage, progress, error, error_code, items:[{job_id, title, score, stage1_score, subscores, matched, missing, reason, degraded, degraded_reason, analysis_status, report?}]}` |
| `GET /api/job-matches/{task_id}/items/{job_id}/context` | 返回可直接传给现有诊断和面试接口的 `diagnose_request`、`interview_request` |

真实 AI 成功时，`report` 与 `/api/diagnose` 响应结构一致；降级时只出基础分。面试只使用 context 中的原简历 ID 和 JD 快照。

### 页面关系

首页、选岗、结果和历史记录分别使用根路径、`#jobs`、`#result` 和 `#records`。结果页保留当前排名选择，详情和诊断作为页签切换。面试时隐藏导航和排名，退出时回到原岗位。当前浏览器保留最近 24 小时内的 10 个任务入口，实际任务仍受服务端保留时间约束。

## 模拟面试（单人 · 五轮）

从匹配结果中的岗位进入。会话关联本次简历和岗位描述快照。

### 流程

确认（简历名 / 岗位摘要 / 轮次说明）→ `POST /api/interviews` 拿第一题 →
回答后 `POST /api/interviews/{id}/answers` 拿反馈 + 下一题 → 五轮后展示汇总。

轮数以接口返回的 `max_rounds` 为准，页面不写死轮数（创建前的确认页用契约默认值 5）。
输入框支持浏览器原生语音识别（简体中文），识别文字进可编辑输入框，**不自动提交、不上传原始音频**；
不支持或权限被拒时仍可正常打字。

### 两个接口

| 接口 | 说明 |
| --- | --- |
| `POST /api/interviews` | `{resume_id, jd_text}` → 201 `{interview_id, status, round, max_rounds, question}` |
| `POST /api/interviews/{id}/answers` | `{question_id, answer_text}` → 200 `{feedback, next_question, ...}` |

`round` 语义：创建响应里是**当前题号**，回答响应里是**刚完成的轮次**；第五轮后
`status="completed"`、`next_question=null`。字段定义见 `src/types.ts`。

### 实现要点

- 回答去空白后 20–3000 字，按钮随校验与请求状态禁用；提交中 textarea 只读但内容保留
- 失败保留输入可直接重试；`404/410` 判定会话失效，给「重新开始」入口
- 请求超时单独走 `VITE_API_INTERVIEW_TIMEOUT`（默认 90s），不与诊断/上传混用
- 防重复提交用 `useRef` 同步闸门（`setState` 异步，快速双击会漏拦）；同一题重试在
  mock 里命中缓存，不会重复追加消息
- 准入看简历全文是否可用：解析失败的不给入口，`need_review` 的进入前提示先核对
- 不展示「录用建议」「通过概率」等没有依据的判断

### 演示覆盖

内置五道题和五套示例反馈。当前标签页可恢复上次会话已提交的轮次。真实报告和核对提示取自面试报告接口。演示模式没有额外生成报告。

## 保留模块

旧的单份文本诊断与一份 JD 对多份简历的批量筛选保留在源码中，和重构前一样没有主导航入口。前文对应接口说明供维护这些模块使用。
