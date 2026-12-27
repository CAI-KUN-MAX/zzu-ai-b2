# 面试复盘与成长中心：本地验收记录

## 当前结论

已完成本地实现和主要专项验证；完整验收仍有保留：全量后端测试中两项上传临时文件清理断言受禁止删除规则限制而失败，另有五项测试跳过。真实模型练习复验通过一次虚构样例，浏览器中的练习使用模拟模型。对比中重复问题使用完全相同文本匹配，能力改善按评分区间判断，不推断不同措辞是否指同一问题。未部署、提交或推送。

## 验证结果

| 项目 | 结果与范围 |
| --- | --- |
| 成长专项 | 17 项通过，覆盖评分、原文引用、租约与中断恢复、历史补生成、权限隔离、练习幂等、额外字段过滤和必填字段校验、模型格式修复模拟及 PDF。 |
| 原面试回归 | 48 项通过。为避免测试请求真实模型，新复盘生成在此回归中使用失败模拟；测试临时目录保留。 |
| 历史记录回归 | 5 项通过，测试临时目录保留。 |
| 后端全量回归 | 217 项中 210 项通过、2 项失败、5 项跳过。为遵守禁止删除规则，运行时保留临时目录并阻止 `Path.unlink`；两项上传测试要求临时文件必须被删除，因此失败。没有修改测试断言。 |
| 前端 | 21 项现有测试通过；TypeScript 检查和生产构建通过。 |
| Python 编译 | `compileall` 通过，缓存写入独立目录。 |
| 真实模型 | 仅使用虚构简历、岗位和五轮回答。复盘首次两次输出未通过校验；获授权再次验证后，一次样例返回六个维度、五轮复盘和六个有效评分并通过程序校验。专项练习早期验证出现额外字段（`extra_forbidden`）；修复字段提取并获授权复验后，成功生成一道题、反馈及两条改进建议。未人工验证所有分析内容。 |
| 浏览器 | 本地隔离库使用虚构记录，验证首页和历史入口、目标保存、报告与逐题展开、同方向对比、不同方向不计算涨跌、PDF 下载、模拟练习题与反馈及记录。390px 视口检查过布局与横向溢出；不是真机测试。面试完成页入口已接线，但未在浏览器中从头完成一次五轮真实面试。 |
| PDF | 实际下载的虚构报告为两页；检查了中文标题、回答文本、雷达图、分页与联系方式遮盖。独立复审发现长中文越界和部分联系方式未遮盖，修复后以合成长文本和常见手机号、座机、邮箱、微信格式进行专项验证；其他未识别的联系方式格式仍可能需要人工核对。 |
| 独立审查 | 只读审查指出评分标准、引用、可比性竞态、脱敏和恢复等问题，主 Agent 已修复并执行相关测试；最终复审还指出问题文本无法可靠做语义对应，当前按可核验评分区间和完全一致文本展示。 |

测试保留了隔离临时目录、构建目录、编译缓存和 PDF 预览；没有清理这些文件。

## 本次项目文件清单

修改：

- `AGENTS.md`
- `backend/requirements.txt`
- `backend/app/guest_access.py`
- `backend/app/interviews.py`
- `backend/app/main.py`
- `backend/app/routers/interviews.py`
- `frontend/src/App.tsx`
- `frontend/src/components/HistoryPage.tsx`
- `frontend/src/components/InterviewPage.tsx`
- `frontend/src/components/JobResultPage.tsx`

新增：

- `backend/INTERVIEW_GROWTH_API.md`
- `backend/INTERVIEW_GROWTH_ACCEPTANCE.md`
- `backend/app/growth_pdf.py`
- `backend/app/growth_repository.py`
- `backend/app/growth_schemas.py`
- `backend/app/growth_scoring.py`
- `backend/app/growth_service.py`
- `backend/app/routers/growth.py`
- `backend/examples/growth_report_response.json`
- `backend/scripts/validate_growth_live.py`
- `backend/scripts/validate_growth_practice_live.py`
- `backend/tests/test_growth_http.py`
- `backend/tests/test_growth_repository.py`
- `backend/tests/test_growth_scoring.py`
- `backend/tests/test_growth_service.py`
- `frontend/src/api/growth.ts`
- `frontend/src/components/GrowthPage.tsx`

生成或保留的工作产物包括 `growth-baseline-build-20261226/`、`growth-build-20261226/`、`growth-final-build-20261226/`、`growth-final-verified-20261226/`、`growth-pycache-20261226/` 和 `growth-ui-data-20261226/`，以及下载目录中的 `interview-report.pdf` 和系统临时目录中的测试数据。`growth-ui-data-20261226/fixture_app.py` 仅用于本地隔离验收，其临时服务已停止，不应作为生产入口。

PyMuPDF 已按用户明确授权加入生产依赖；项目实际发布前仍需核对该库授权是否适用。

## 后续修复与复验补充

- 在上一轮七项本地修复基础上，针对真实模型返回的 `priorities` 和 `weaknesses` 数量不足，补充明确数量要求和针对字段的纠正提示；没有放宽字段数量或用虚构内容填充。
- 成长专项测试现为 20 项通过，包含数量不足时的模拟纠正；Python 编译和前端类型检查通过。
- 使用虚构简历、岗位和回答进行真实模型复验：第一次输出的重点问题数量不足且项目实践证据字段缺失；程序纠正后，第二次输出通过校验，包含六个维度、五轮复盘和六项有效评分。一次样例通过不代表模型每次都能成功，也未逐条人工核验评价真实性。
- 浏览器使用隔离数据库和虚构报告验证旧专业大类不可直接比较、人工选择细分方向后同方向趋势及分数变化；390px 视口未发现横向溢出，不是真机测试。报告生成完成时的刷新竞态和身份切换竞态仍未进行浏览器端验证。
- 本轮新增隔离数据目录 `growth-validation-20261227/`，已保留；本轮没有清理测试文件。此前全量测试两项受禁止删除规则影响的失败和五项跳过仍未重新验证。
- 随后补充第五轮回答重放的 HTTP 端到端测试：失败报告不会因相同回答重放而自动重试，明确点击重试才再次调用；成长专项共 21 项通过。
- 进一步修正首次轮询已直接看到成功状态时可能保留旧概览的问题：成功状态会单独触发一次概览刷新，避免与报告轮询互相触发循环。前端现有 21 项测试、类型检查及生产构建通过；该竞态和身份切换尚未完成浏览器端验证。
- 本轮浏览器工具后来不可用，桌面工具检查时返回权限错误，因此上述刷新竞态未作浏览器验证。新增构建目录 `growth-race-verify-20261227/` 已保留。
