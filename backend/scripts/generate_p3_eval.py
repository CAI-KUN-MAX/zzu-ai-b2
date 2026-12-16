"""Generate 15 synthetic resumes, run hybrid recall Top20 across the full catalogue,
and produce a pre-labeled annotation file (CSV + JSON) for human spot-check.

Does NOT compute Precision@5 / Recall@20 or any evaluation metrics before human confirmation.
"""
from __future__ import annotations

import asyncio
import csv
import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

load_dotenv(BACKEND_DIR / ".env")
if not os.getenv("ZHIPUAI_API_KEY") and os.getenv("LLM_API_KEY"):
    os.environ["ZHIPUAI_API_KEY"] = os.environ["LLM_API_KEY"]

from app import job_embedding, matching
from app.hybrid_index import rrf_fuse
from app.ingestion import Store
from app.job_matching import GENERIC_JOB_TERMS, base_scores
from app.job_repository import JobRepository

SYNTHETIC_RESUMES = [
    {
        "resume_id": "syn_01_ai_app",
        "direction": "AI应用开发",
        "expected_categories": ["计算机"],
        "domain_keywords": ["ai", "大模型", "llm", "agent", "智能体", "rag", "langchain", "应用开发", "智能化", "nlp", "算法", "python"],
        "core_skills": ["python", "fastapi", "langchain", "rag", "prompt", "function calling", "faiss", "milvus", "pytorch", "embedding", "bm25"],
        "text": (
            "姓名：林致远\n求职意向：AI应用开发工程师 / 大模型应用工程师\n"
            "教育背景：华东理工大学 计算机科学与技术 本科 2027届（GPA 3.7/4.0，CET-6 560）。\n"
            "专业技能：熟练掌握 Python、FastAPI、LangChain、RAG 检索增强生成、Prompt Engineering、Function Calling；"
            "熟悉 OpenAI/智谱 API 调用、向量数据库（FAISS/Milvus）、BM25 混合检索、PyTorch、SQL、MySQL、Docker、Git。\n"
            "项目经历：\n"
            "1. 企业知识库智能问答与 Agent 平台（核心开发，2026.03-2026.08）：基于 Python 与 FastAPI 搭建异步后端服务，"
            "设计 BM25 + Embedding-3 混合召回与 RRF 融合排序，支持多文档 PDF/DOCX 解析切块与 Function Calling 工具调用，"
            "将问答准确率从 68% 提升至 86%，单次检索延迟控制在 300ms 内。\n"
            "2. 校园招聘简历诊断助手（独立开发，2025.09-2026.01）：使用大模型结构化输出 JSON 报告，"
            "实现异步任务队列与 SQLite 结果缓存，编写 unittest 自动化测试覆盖 40+ 核心用例。\n"
            "实习经历：星火智算科技有限公司 AI 应用开发实习生（2026.06-2026.09），参与内部客服 Agent 评测集构建与 Prompt 迭代优化。"
        ),
    },
    {
        "resume_id": "syn_02_ai_algo",
        "direction": "算法/机器学习",
        "expected_categories": ["计算机"],
        "domain_keywords": ["算法", "机器学习", "深度学习", "视觉", "图像", "nlp", "大模型", "ai", "推荐", "搜索"],
        "core_skills": ["pytorch", "python", "c++", "transformer", "cnn", "opencv", "onnx", "tensorrt", "linux", "cuda"],
        "text": (
            "姓名：赵景行\n求职意向：算法工程师 / 机器学习算法工程师\n"
            "教育背景：哈尔滨工业大学 人工智能 硕士 2027届（GPA 3.8/4.0，CET-6 580）。\n"
            "专业技能：精通 Python、PyTorch、深度学习模型训练与微调（LoRA/SFT）；熟练掌握 Transformer、CNN、目标检测（YOLO）、"
            "图像分割、OpenCV、C++、ONNX/TensorRT 模型量化与部署、Linux、CUDA、Git。\n"
            "项目经历：\n"
            "1. 工业表面缺陷视觉检测与边缘部署（项目负责人，2025.10-2026.06）：改进 YOLOv8 特征融合模块并引入自监督预训练，"
            "在复杂光照下 mAP@0.5 提升 4.2%，通过 TensorRT FP16 量化在边缘设备实现 45 FPS 实时推理。\n"
            "2. 多模态图文检索与重排模型研究（核心成员，2025.03-2025.09）：基于 CLIP 架构进行难负样本挖掘对比学习，"
            "在内部评测集 Recall@10 提升 6.8%，发表 CCF-B 类会议论文一篇。\n"
            "实习经历：深瞳感知算法研究院 计算机视觉算法实习生（2026.06-2026.09），负责点云与图像融合检测模型训练及推理加速。"
        ),
    },
    {
        "resume_id": "syn_03_java_backend",
        "direction": "Java后端开发",
        "expected_categories": ["计算机"],
        "domain_keywords": ["java", "后端", "后台", "服务端", "软件研发", "软件开发", "研发工程师", "开发工程师"],
        "core_skills": ["java", "spring boot", "spring cloud", "mybatis", "mysql", "redis", "rabbitmq", "kafka", "jvm", "linux", "docker"],
        "text": (
            "姓名：陈明轩\n求职意向：Java后端开发工程师\n"
            "教育背景：南京邮电大学 软件工程 本科 2027届（GPA 3.6/4.0，CET-6 525）。\n"
            "专业技能：熟练掌握 Java、Spring Boot、Spring Cloud、MyBatis-Plus、MySQL、Redis、RabbitMQ/Kafka；"
            "熟悉 JVM 调优、Linux 常用命令、Docker、Nginx、Git、RESTful API 设计与分布式锁。\n"
            "项目经历：\n"
            "1. 高并发校园二手交易与秒杀系统（后端负责人，2026.02-2026.07）：采用 Spring Boot + MyBatis-Plus + MySQL 分库分表思路，"
            "使用 Redis 缓存热点商品并结合 Lua 脚本防超卖，通过 RabbitMQ 异步削峰处理订单创建，压测 QPS 达到 1800+，接口 P99 延迟低于 120ms。\n"
            "2. 实验室设备预约与审批微服务（核心开发，2025.09-2026.01）：基于 Spring Cloud Gateway 与 Nacos 拆分用户、设备、预约三个微服务，"
            "使用 JWT 实现统一鉴权与 RBAC 权限控制，优化 MySQL 慢查询索引使报表接口耗时从 1.4s 降至 180ms。\n"
            "实习经历：云帆数科 Java 后端实习生（2026.06-2026.09），负责订单查询与对账模块接口开发、单元测试编写及线上日志排查。"
        ),
    },
    {
        "resume_id": "syn_04_go_cpp_backend",
        "direction": "Go/C++服务端开发",
        "expected_categories": ["计算机"],
        "domain_keywords": ["c++", "go", "golang", "后端", "服务端", "后台", "基础架构", "云计算", "软件研发", "系统开发"],
        "core_skills": ["go", "golang", "c++", "linux", "docker", "kubernetes", "k8s", "grpc", "mysql", "redis", "tcp"],
        "text": (
            "姓名：孙浩然\n求职意向：后端开发工程师 / Go服务端开发 / C++研发工程师\n"
            "教育背景：电子科技大学 计算机科学与技术 本科 2027届（GPA 3.65/4.0，CET-6 530）。\n"
            "专业技能：熟练掌握 Go (Golang)、C++17、Linux 系统编程、TCP/IP 与 HTTP 协议、gRPC、MySQL、Redis；"
            "熟悉 Docker、Kubernetes (K8s)、Prometheus 监控、高并发协程调度与内存排查工具。\n"
            "项目经历：\n"
            "1. 分布式任务调度与日志采集平台（核心开发，2026.01-2026.07）：使用 Go + gRPC + etcd 实现多节点心跳检测与故障转移，"
            "支持每日 500 万条日志并发写入与索引查询，通过连接池与批量刷盘降低 CPU 占用 35%。\n"
            "2. 高性能 C++ 网络代理服务器（独立开发，2025.08-2025.12）：基于 Linux epoll 与 Reactor 线程模型实现非阻塞 IO 转发，"
            "支持 HTTP/1.1 长连接复用，单机并发连接数稳定支持 10,000+。\n"
            "实习经历：极速云基础架构部 服务端开发实习生（2026.06-2026.09），参与容器调度网关维护与性能压测。"
        ),
    },
    {
        "resume_id": "syn_05_frontend",
        "direction": "Web前端开发",
        "expected_categories": ["计算机"],
        "domain_keywords": ["前端", "web", "react", "vue", "typescript", "javascript", "客户端", "全栈"],
        "core_skills": ["typescript", "javascript", "react", "vue", "html5", "css3", "tailwind", "vite", "webpack", "node.js"],
        "text": (
            "姓名：周思琪\n求职意向：Web前端开发工程师\n"
            "教育背景：武汉理工大学 数字媒体技术 本科 2027届（GPA 3.75/4.0，CET-6 540）。\n"
            "专业技能：熟练掌握 TypeScript、JavaScript(ES6+)、React 18、Vue 3、HTML5、CSS3、Tailwind CSS、Vite、Webpack；"
            "熟悉状态管理（Redux/Pinia）、HTTP 协议、浏览器渲染与性能优化、响应式布局、Git、Node.js 基础。\n"
            "项目经历：\n"
            "1. 实时协作数据分析看板（前端负责人，2026.03-2026.08）：基于 React 18 + TypeScript + Vite + Tailwind CSS 开发多维图表与筛选面板，"
            "封装可复用表格与异步轮询 Hook，通过代码分割、虚拟列表与防抖节流将首屏加载时间缩短 42%，支持桌面与移动端自适应。\n"
            "2. 在线求职辅导与模拟面试平台前端（核心开发，2025.10-2026.02）：使用 Vue 3 + Pinia 实现简历上传拖拽、分步进度反馈与报告详情页，"
            "接入语音识别与音频播放，编写 Vitest 组件测试保障核心交互稳定。\n"
            "实习经历：极光互动 前端开发实习生（2026.06-2026.09），参与后台管理系统页面重构与 UI 组件库维护，修复跨浏览器兼容性问题 20 余项。"
        ),
    },
    {
        "resume_id": "syn_06_data_analyst",
        "direction": "数据分析",
        "expected_categories": ["计算机", "经管财会"],
        "domain_keywords": ["数据分析", "商业分析", "数据运营", "bi", "数仓", "数据挖掘", "策略分析"],
        "core_skills": ["sql", "python", "pandas", "numpy", "excel", "tableau", "powerbi", "hive", "a/b测试", "统计学"],
        "text": (
            "姓名：吴雨桐\n求职意向：数据分析师 / 商业数据分析师\n"
            "教育背景：中南财经政法大学 应用统计学 本科 2027届（GPA 3.82/4.0，CET-6 570）。\n"
            "专业技能：精通 SQL（MySQL/Hive）、Excel（数据透视表/VBA）、Python（Pandas/NumPy/Scikit-learn）；"
            "熟练使用 Tableau、PowerBI 搭建业务看板；掌握假设检验、漏斗分析、留存分析、RFM 分层与 A/B 测试实验设计。\n"
            "项目经历：\n"
            "1. 电商用户流失预警与促活策略分析（项目负责人，2026.02-2026.06）：基于 80 万条脱敏交易记录，使用 SQL 与 Python 构建 RFM 分群模型，"
            "结合逻辑回归识别高流失风险人群，输出差异化券包策略方案，模拟测算复购率可提升 5.4%。\n"
            "2. 校园外卖平台履约时效 BI 监控体系（核心成员，2025.09-2026.01）：梳理下单-接单-配送核心指标口径，"
            "在 Tableau 中搭建异常波动预警看板，定位高峰期运力瓶颈时段。\n"
            "实习经历：数语零售科技有限公司 数据分析实习生（2026.06-2026.09），负责周报自动化取数脚本维护与营销活动复盘报告撰写。"
        ),
    },
    {
        "resume_id": "syn_07_product_manager",
        "direction": "产品经理",
        "expected_categories": ["计算机", "经管财会"],
        "domain_keywords": ["产品经理", "产品", "ai产品", "b端产品", "需求分析", "策划", "项目经理"],
        "core_skills": ["prd", "axure", "figma", "sql", "需求分析", "用户调研", "竞品分析", "数据分析", "原型设计"],
        "text": (
            "姓名：郑嘉豪\n求职意向：产品经理 / AI产品经理\n"
            "教育背景：四川大学 信息管理与信息系统 本科 2027届（GPA 3.7/4.0，CET-6 555）。\n"
            "专业技能：熟练掌握 PRD 文档撰写、需求拆解与优先级排序、竞品分析、用户访谈、Axure、Figma、XMind、SQL 基础取数；"
            "熟悉敏捷开发流程（Scrum）及大模型应用常见交互范式，具备良好跨部门沟通推进能力。\n"
            "项目经历：\n"
            "1. 高校智能选课与学业规划小程序（产品负责人，2026.01-2026.07）：调研 120+ 名在校生痛点，完成功能架构、流程图与高保真原型，"
            "协调 3 名研发与 1 名设计完成 MVP 上线，上线首月留存率达 46%，根据埋点漏斗迭代筛选交互。\n"
            "2. B端企业知识库检索体验优化方案（核心成员，2025.09-2025.12）：分析 500 条失败查询日志，提出引用溯源与多轮澄清方案并完成评审。\n"
            "实习经历：智联云科技有限公司 产品经理实习生（2026.06-2026.09），协助负责 SaaS 后台权限中心改版需求跟进、验收测试与上线复盘。"
        ),
    },
    {
        "resume_id": "syn_08_qa_test",
        "direction": "软件测试/测开",
        "expected_categories": ["计算机", "电子机械"],
        "domain_keywords": ["测试", "测开", "质量保证", "qa", "测试开发", "自动化测试"],
        "core_skills": ["python", "pytest", "selenium", "postman", "jmeter", "sql", "linux", "jenkins", "git", "接口测试"],
        "text": (
            "姓名：黄子涵\n求职意向：软件测试工程师 / 测试开发工程师\n"
            "教育背景：西安电子科技大学 软件工程 本科 2027届（GPA 3.55/4.0，CET-6 510）。\n"
            "专业技能：熟练掌握软件测试理论、测试用例设计（等价类/边界值/场景法）、Python、Pytest、Selenium、Postman 接口测试、"
            "JMeter 性能压测；熟悉 MySQL 数据校验、Linux 日志排查、Charles 抓包、Git 与 Jenkins CI 集成。\n"
            "项目经历：\n"
            "1. 在线教育平台接口与 UI 自动化测试框架（核心开发，2026.02-2026.07）：基于 Python + Pytest + Requests + Allure 搭建接口自动化框架，"
            "覆盖 160+ 核心接口用例并接入 Jenkins 定时回归，回归测试人力耗时减少 65%。\n"
            "2. 支付下单链路性能压测专项（负责人，2025.10-2026.01）：使用 JMeter 设计阶梯并发压测脚本，定位数据库连接池瓶颈并协助研发修复。\n"
            "实习经历：明捷软件 测试实习生（2026.06-2026.09），负责版本需求评审、功能测试、缺陷跟踪闭环（Jira）及上线前回归验证。"
        ),
    },
    {
        "resume_id": "syn_09_embedded",
        "direction": "嵌入式开发",
        "expected_categories": ["计算机", "电子机械"],
        "domain_keywords": ["嵌入式", "单片机", "驱动", "固件", "mcu", "arm", "rtos", "硬件软件", "物联网"],
        "core_skills": ["c", "c++", "stm32", "freertos", "rtos", "linux", "can", "spi", "i2c", "uart", "arm"],
        "text": (
            "姓名：刘博文\n求职意向：嵌入式软件工程师 / 嵌入式开发工程师\n"
            "教育背景：北京理工大学 自动化 本科 2027届（GPA 3.68/4.0，CET-6 520）。\n"
            "专业技能：熟练掌握 C/C++、STM32、ARM Cortex-M/A 架构、FreeRTOS 实时操作系统、Embedded Linux 应用与驱动开发；"
            "熟悉 UART/SPI/I2C/CAN 通信协议、示波器与逻辑分析仪调试、Makefile/CMake、Git。\n"
            "项目经历：\n"
            "1. 智能仓储 AGV 底层运动控制器（核心开发，2026.01-2026.07）：基于 STM32F407 + FreeRTOS 实现电机 PID 闭环控制与 CAN 总线通信，"
            "优化中断响应与任务优先级调度，定位误差控制在 ±2mm 内。\n"
            "2. 工业环境多传感器采集网关（独立开发，2025.08-2025.12）：在嵌入式 Linux 平台开发 I2C/RS485 采集程序与 MQTT 上报服务，"
            "实现断网本地缓存与重连续传。\n"
            "实习经历：智控电子科技有限公司 嵌入式软件实习生（2026.06-2026.09），参与车载外设固件调试、低功耗优化及单元测试。"
        ),
    },
    {
        "resume_id": "syn_10_ui_ux",
        "direction": "UI/UX交互设计",
        "expected_categories": ["艺术设计", "计算机"],
        "domain_keywords": ["ui", "ux", "交互设计", "用户体验", "视觉设计", "平面设计", "产品设计", "设计师"],
        "core_skills": ["figma", "sketch", "photoshop", "illustrator", "用户研究", "可用性测试", "交互原型", "用户访谈", "设计规范"],
        "text": (
            "姓名：许清妍\n求职意向：UX设计师 / UI交互设计师 / 用户体验设计\n"
            "教育背景：江南大学 工业设计（交互方向） 本科 2027届（GPA 3.85/4.0，CET-6 550）。\n"
            "专业技能：精通 Figma、Sketch、Photoshop、Illustrator、Principle 动效；熟练掌握用户研究、用户访谈、用户旅程图、"
            "信息架构、交互原型制作、Design System 组件规范建设及可用性测试。\n"
            "项目经历：\n"
            "1. 智慧养老健康监测 App 体验重构（主设计师，2026.02-2026.07）：深度访谈 24 位老年用户及家属，梳理适老化字体、对比度与语音辅助规范，"
            "通过两轮可用性测试将核心挂号任务完成率从 62% 提升至 91%。\n"
            "2. 校园数字展馆 Web 端视觉与交互设计（核心设计，2025.09-2026.01）：使用 Figma 建立统一色彩与组件库，"
            "配合前端工程师走查还原度并交付切图标注。\n"
            "实习经历：橙光设计工作室 UI/UX 设计实习生（2026.06-2026.09），参与 B 端数据后台界面改版及营销专题视觉设计。"
        ),
    },
    {
        "resume_id": "syn_11_finance_audit",
        "direction": "财务/审计",
        "expected_categories": ["经管财会"],
        "domain_keywords": ["财务", "会计", "审计", "税务", "风控", "资金", "成本", "财会", "金融"],
        "core_skills": ["会计核算", "财务报表", "财务分析", "审计", "excel", "税务", "用友", "金蝶", "sap", "预算"],
        "text": (
            "姓名：方静怡\n求职意向：财务管培生 / 会计核算 / 财务审计助理\n"
            "教育背景：上海财经大学 会计学 本科 2027届（GPA 3.78/4.0，CET-6 585，已通过初级会计职称，CPA 会计/审计备考中）。\n"
            "专业技能：熟练掌握企业会计准则、会计核算、三大财务报表编制与分析、成本费用审核、纳税申报基础、审计工作底稿整理；"
            "精通 Excel（VLOOKUP/透视表/财务函数）、熟悉用友/金蝶 ERP 与 SAP 基础操作。\n"
            "项目经历：\n"
            "1. 上市制造业企业近三年财务健康度诊断（组长，2026.03-2026.06）：运用杜邦分析法与现金流比率拆解盈利与偿债能力，"
            "识别应收账款周转异常并撰写 1.2 万字财务分析报告。\n"
            "2. 模拟企业年度预算编制与差异追踪项目（核心成员，2025.10-2026.01）：使用 Excel 搭建滚动预算模板，对比实际支出并分析偏差原因。\n"
            "实习经历：信达会计师事务所 审计实习生（2026.06-2026.08），协助执行货币资金函证、存货监盘、凭证抽查及底稿归档工作。"
        ),
    },
    {
        "resume_id": "syn_12_marketing_ops",
        "direction": "市场/运营",
        "expected_categories": ["经管财会", "外语传播"],
        "domain_keywords": ["运营", "市场", "品牌", "推广", "新媒体", "电商", "销售", "增长", "策划", "内容"],
        "core_skills": ["活动策划", "新媒体运营", "内容运营", "用户增长", "数据分析", "文案", "excel", "剪映", "小红书", "抖音"],
        "text": (
            "姓名：宋佳宁\n求职意向：运营专员 / 市场品牌推广 / 电商运营\n"
            "教育背景：暨南大学 市场营销 本科 2027届（GPA 3.68/4.0，CET-6 545）。\n"
            "专业技能：熟练掌握活动策划与执行、新媒体运营（公众号/小红书/抖音）、短视频脚本与剪映剪辑、用户增长与私域转化、"
            "基础数据分析（Excel 漏斗与 ROI 复盘）、竞品调研与品牌文案撰写。\n"
            "项目经历：\n"
            "1. 校园文创品牌春季新品社媒推广（策划负责人，2026.03-2026.06）：统筹小红书与抖音 15 篇种草内容及校园 KOC 联动，"
            "单月曝光量突破 28 万，带动小程序转化率提升 3.2 个百分点。\n"
            "2. 知识付费社群裂变增长实战（核心成员，2025.09-2025.12）：设计海报分层测试与阶梯奖励机制，3 周新增精准用户 2600+ 人。\n"
            "实习经历：星辰消费品有限公司 品牌营销实习生（2026.06-2026.09），协助大促电商页面策划、达人建联投放及推广数据复盘。"
        ),
    },
    {
        "resume_id": "syn_13_mech_hardware",
        "direction": "机械/结构设计",
        "expected_categories": ["电子机械"],
        "domain_keywords": ["机械", "结构", "设备", "工艺", "制造", "工业工程", "品质", "机电", "硬件"],
        "core_skills": ["solidworks", "autocad", "cad", "ansys", "ug", "proe", "有限元分析", "bom", "公差分析", "机械设计"],
        "text": (
            "姓名：马振宇\n求职意向：机械设计工程师 / 结构工程师 / 设备工程师\n"
            "教育背景：大连理工大学 机械设计制造及其自动化 本科 2027届（GPA 3.62/4.0，CET-6 505）。\n"
            "专业技能：熟练掌握 SolidWorks、AutoCAD、UG/NX 三维建模与工程图出图、ANSYS 有限元结构强度与热仿真；"
            "熟悉机械加工工艺、钣金与注塑结构设计、GD&T 公差分析、BOM 管理及设备装配调试。\n"
            "项目经历：\n"
            "1. 自动化分拣机械臂末端执行器设计（核心设计，2026.01-2026.07）：使用 SolidWorks 完成夹爪结构设计与运动干涉检查，"
            "通过 ANSYS 静力学有限元分析减重 18% 同时满足 5kg 负载安全系数要求，完成样机加工与装配测试。\n"
            "2. 精密零件生产线工装夹具改进（参与成员，2025.09-2025.12）：优化定位销与快换结构，单件装夹时间缩短 25%。\n"
            "实习经历：华工精密装备有限公司 机械工艺实习生（2026.06-2026.09），参与非标自动化设备图纸校核、试产跟线及异常问题记录。"
        ),
    },
    {
        "resume_id": "syn_14_chem_material",
        "direction": "化工/新能源材料",
        "expected_categories": ["化工材料", "生物医药"],
        "domain_keywords": ["材料", "化工", "化学", "电芯", "电池", "新能源", "合成", "研发", "实验", "高分子"],
        "core_skills": ["电化学", "xrd", "sem", "锂电池", "电芯", "材料表征", "origin", "有机合成", "实验设计", "hplc"],
        "text": (
            "姓名：沈知行\n求职意向：材料研发工程师 / 化工研发 / 新能源电芯研发\n"
            "教育背景：天津大学 材料科学与工程 硕士 2027届（GPA 3.76/4.0，CET-6 565）。\n"
            "专业技能：熟练掌握锂离子电池正负极材料制备、扣式电池组装与电化学性能测试（CV/EIS/循环充放电）；"
            "熟悉 XRD、SEM、TEM、TGA、FTIR 等材料表征手段及 Origin 数据分析、DOE 正交实验设计、实验室安全与中英文文献调研。\n"
            "项目经历：\n"
            "1. 高镍三元正极材料表面包覆改性研究（课题负责人，2025.09-2026.07）：采用湿法包覆优化界面稳定性，"
            "通过 SEM/XRD 表征结构形貌，1C 倍率下 300 周循环容量保持率由 81% 提升至 90.5%。\n"
            "2. 固态电解质浆料分散工艺优化（核心成员，2025.03-2025.08）：设计正交实验评估粘结剂与固含量对极片剥离强度的影响。\n"
            "实习经历：远景新能材料研究院 电芯材料实习生（2026.06-2026.09），协助完成极片涂布小试、电性能测试数据汇总与实验报告撰写。"
        ),
    },
    {
        "resume_id": "syn_15_legal",
        "direction": "法务/合规",
        "expected_categories": ["文法教育"],
        "domain_keywords": ["法务", "合规", "法律", "风控", "知识产权", "合同", "审查"],
        "core_skills": ["合同审查", "民商法", "劳动法", "法律检索", "合规", "知识产权", "法律文书", "公司法", "法考"],
        "text": (
            "姓名：顾明月\n求职意向：法务专员 / 合规专员 / 法务管理岗\n"
            "教育背景：中国政法大学 法学 本科 2027届（GPA 3.8/4.0，CET-6 590，已通过国家统一法律职业资格考试客观题并备考主观题）。\n"
            "专业技能：扎实掌握民法典、公司法、劳动法、知识产权法与数据合规基础；熟练进行买卖/采购/服务/保密等商事合同起草与审查、"
            "威科先行/北大法宝法律检索、法律意见书与诉讼文书撰写及合规风险排查。\n"
            "项目经历：\n"
            "1. 互联网企业个人信息保护与用户协议合规模拟评估（组长，2026.02-2026.06）：对照《个人信息保护法》梳理 12 项隐私政策风险点，"
            "输出条款修订建议清单与合规自查表。\n"
            "2. 模拟商事仲裁与建设工程合同纠纷竞赛（主力辩手，2025.10-2026.01）：负责证据链整理、法律检索与答辩状起草，获校级一等奖。\n"
            "实习经历：君合正律师事务所 实习生（2026.06-2026.09），协助合伙人审核常规商事合同 40 余份、整理案件卷宗及跟进工商合规查询。"
        ),
    },
]


def extract_jd_skill_points(jd_text: str, limit: int = 12) -> list[str]:
    terms = [t for t in matching.jd_terms(jd_text) if t not in GENERIC_JOB_TERMS]
    return terms[:limit]


def pre_label_pair(resume: dict, job: dict, matched: list[str], missing: list[str], vec_sim: float) -> tuple[str, str]:
    """Strict rule-based pre-labeling for human spot-check.

    Criteria:
    - 强相关: job title directly aligns with the resume's target direction (not an off-track specialty)
      AND core skill overlap >= 2 (or JD skill coverage >= 0.40 with >= 1 core skill).
    - 弱相关: adjacent/partial-match direction (e.g., full-stack/cross-track role with shared skills,
      or same category with partial skill overlap >= 1 core skill / coverage >= 0.25).
    - 不相关: off-direction title and minimal skill overlap.
    """
    title_l = job["title"].lower()
    jd_l = job["jd_text"].lower()
    cat = job["category"]

    title_hits = [kw for kw in resume["domain_keywords"] if kw in title_l]
    core_hits = [sk for sk in resume["core_skills"] if sk in jd_l or sk in title_l]
    in_expected_cat = cat in resume["expected_categories"]

    total_terms = max(1, len(matched) + len(missing))
    skill_cov = len(matched) / total_terms

    # Check if title signals a different specialized track than the resume's direction
    conflict_tracks = {
        "Java后端开发": ["ai应用", "大模型", "算法", "前端", "测试", "数据治理", "嵌入式", "全栈"],
        "Go/C++服务端开发": ["ai应用", "大模型", "前端", "测试", "嵌入式", "java"],
        "Web前端开发": ["后端", "服务端", "ai应用", "算法", "测试", "全栈", "嵌入式"],
        "数据分析": ["ai技术", "算法", "前端", "后端", "开发工程师", "测试"],
        "产品经理": ["开发工程师", "算法", "测试", "研发工程师"],
        "软件测试/测开": ["算法", "前端", "产品经理"],
        "嵌入式开发": ["前端", "产品经理", "数据分析", "ai应用"],
        "UI/UX交互设计": ["后端", "算法", "测试", "嵌入式"],
        "财务/审计": ["销售", "开发", "算法", "运营"],
        "市场/运营": ["开发", "算法", "财务", "法务"],
        "机械/结构设计": ["软件", "算法", "前端", "财务"],
        "化工/新能源材料": ["软件", "前端", "财务", "法务"],
        "法务/合规": ["开发", "算法", "销售", "运营"],
    }
    conflicts = [kw for kw in conflict_tracks.get(resume["direction"], []) if kw in title_l]

    # 强相关: direct title match without track conflict + solid skill overlap
    if title_hits and not conflicts and (len(core_hits) >= 2 or (len(core_hits) >= 1 and skill_cov >= 0.40)):
        reason = (
            f"方向与技能强匹配（标题命中:{'/'.join(title_hits[:3])}，大类:{cat}）；"
            f"核心技能命中 {len(core_hits)} 项（{', '.join(core_hits[:5])}），"
            f"JD技能覆盖 {len(matched)}/{total_terms}（{skill_cov:.0%}），向量相似度 {vec_sim:.3f}"
        )
        return "强相关", reason

    # 弱相关: adjacent track / partial title match / same category with partial skill overlap
    if (
        (title_hits and conflicts)
        or (title_hits and (len(core_hits) >= 1 or skill_cov >= 0.20))
        or (in_expected_cat and len(core_hits) >= 2)
        or (len(core_hits) >= 2 and vec_sim >= 0.65)
    ):
        parts = []
        if conflicts:
            parts.append(f"岗位侧重相邻细分方向（标题含:{'/'.join(conflicts[:2])}）")
        elif title_hits:
            parts.append(f"标题方向相近（{'/'.join(title_hits[:2])}）但核心技能重合偏少")
        elif in_expected_cat:
            parts.append(f"同属大类（{cat}）但岗位方向不完全对口")
        else:
            parts.append(f"跨大类（{cat}）但存在部分技能重合")
        parts.append(f"核心技能命中 {len(core_hits)} 项（{', '.join(core_hits[:4]) or '无'}）")
        parts.append(f"JD技能覆盖 {len(matched)}/{total_terms}（{skill_cov:.0%}），向量相似度 {vec_sim:.3f}")
        return "弱相关", "；".join(parts)

    # 不相关
    reason = (
        f"方向与核心技能均明显偏离（大类:{cat}，标题未命中目标方向，核心技能命中 {len(core_hits)} 项，"
        f"JD技能覆盖 {len(matched)}/{total_terms}（{skill_cov:.0%}），向量相似度 {vec_sim:.3f}）"
    )
    return "不相关", reason


async def main():
    eval_dir = BACKEND_DIR / "eval"
    eval_dir.mkdir(parents=True, exist_ok=True)

    # Save 15 synthetic resumes
    resumes_path = eval_dir / "p3_synthetic_resumes.json"
    resumes_path.write_text(json.dumps(SYNTHETIC_RESUMES, ensure_ascii=False, indent=2), encoding="utf-8")

    with tempfile.TemporaryDirectory(prefix="p3_eval_") as tmp:
        store = Store(Path(tmp))
        store.initialize()
        repo = JobRepository(store)

    candidates = repo.recommendation_candidates(category=None, city=None)
    jobs = [repo.job_dict(j.job_id) for j in candidates]
    jobs_by_id = {j["job_id"]: j for j in jobs}
    candidate_ids = set(jobs_by_id.keys())
    gate = asyncio.Semaphore(4)

    print(f"[P3] Catalogue loaded: {len(jobs)} candidate jobs, vector_index={repo.vector_index.available}", flush=True)

    rows = []
    per_resume_stats = []
    overall_labels = Counter()

    for res in SYNTHETIC_RESUMES:
        row_obj = {"id": res["resume_id"], "name": res["direction"], "text": res["text"]}
        scored = base_scores(row_obj, jobs, recommendation=True)
        scored_by_id = {item["job_id"]: item for item in scored}

        bm25_scores = repo.bm25_index.score(res["text"], candidate_ids)
        bm25_rank = [jid for jid, _ in sorted(bm25_scores.items(), key=lambda kv: (-kv[1], kv[0]))]

        resume_vec = await job_embedding.embed_single(res["text"], gate, timeout=15)
        vec_hits = repo.vector_index.search(resume_vec, candidate_ids, top_k=len(candidate_ids))
        vec_sim_by_id = {jid: sim for jid, sim in vec_hits}
        vec_rank = [jid for jid, _ in vec_hits[:60]]

        rankings = [[item["job_id"] for item in scored]]
        if bm25_rank:
            rankings.append(bm25_rank)
        if vec_rank:
            rankings.append(vec_rank)

        fused = rrf_fuse(rankings)
        top20_ids = sorted(
            candidate_ids,
            key=lambda jid: (-fused.get(jid, 0.0), -scored_by_id[jid]["stage1_score"], jid),
        )[:20]

        res_label_counts = Counter()
        for rank, jid in enumerate(top20_ids, start=1):
            job = jobs_by_id[jid]
            item = scored_by_id[jid]
            jd_points = extract_jd_skill_points(job["jd_text"], limit=12)
            matched = item["matched"]
            missing = item["missing"]
            vec_sim = round(vec_sim_by_id.get(jid, 0.0), 4)
            bm25_val = round(bm25_scores.get(jid, 0.0), 3)
            cov = round(len(matched) / max(1, len(matched) + len(missing)), 3)

            pre_label, pre_reason = pre_label_pair(res, job, matched, missing, vec_sim)
            res_label_counts[pre_label] += 1
            overall_labels[pre_label] += 1

            rows.append({
                "resume_id": res["resume_id"],
                "resume_direction": res["direction"],
                "rank": rank,
                "job_id": jid,
                "job_title": job["title"],
                "company": job["company"],
                "category": job["category"],
                "jd_skill_points": "、".join(jd_points),
                "matched_skills": "、".join(matched[:10]),
                "missing_skills": "、".join(missing[:10]),
                "skill_coverage": cov,
                "rule_score": item["stage1_score"],
                "vector_sim": vec_sim,
                "bm25_score": bm25_val,
                "rrf_score": round(fused.get(jid, 0.0), 6),
                "pre_label": pre_label,
                "pre_label_reason": pre_reason,
                "human_label": "",
                "human_note": "",
            })

        per_resume_stats.append({
            "resume_id": res["resume_id"],
            "direction": res["direction"],
            "强相关": res_label_counts["强相关"],
            "弱相关": res_label_counts["弱相关"],
            "不相关": res_label_counts["不相关"],
        })
        print(
            f"  {res['resume_id']} ({res['direction']}): "
            f"强={res_label_counts['强相关']} 弱={res_label_counts['弱相关']} 无={res_label_counts['不相关']}",
            flush=True,
        )

    # Write CSV (utf-8-sig for Excel compatibility)
    csv_path = eval_dir / "p3_annotation_top20.csv"
    fieldnames = list(rows[0].keys())
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    # Write JSON
    json_path = eval_dir / "p3_annotation_top20.json"
    summary_payload = {
        "status": "awaiting_human_confirmation",
        "note": "预标注结果仅供人工抽查确认；确认前未计算任何评测指标。",
        "resume_count": len(SYNTHETIC_RESUMES),
        "pairs_per_resume": 20,
        "total_pairs": len(rows),
        "pre_label_distribution": dict(overall_labels),
        "per_resume_distribution": per_resume_stats,
        "items": rows,
    }
    json_path.write_text(json.dumps(summary_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[P3] Saved {len(rows)} pairs to {csv_path} and {json_path}", flush=True)
    print(f"[P3] Pre-label totals: {dict(overall_labels)}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
