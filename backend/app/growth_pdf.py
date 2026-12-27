"""Render a report into a paginated PDF using the existing optional PyMuPDF."""

import math

from app.growth_service import redact

LABELS = {
    "professional_knowledge": "专业知识", "logical_thinking": "逻辑思维",
    "communication": "表达能力", "project_practice": "项目实践",
    "problem_solving": "问题解决", "job_fit": "岗位匹配",
}


def render_pdf(report, target="未说明", interview_date="未说明", history="暂无可比较记录"):
    import fitz

    doc = fitz.open()
    font = fitz.Font("china-s")
    page = doc.new_page(width=595, height=842)
    y = 55

    def line(text, size=11):
        nonlocal page, y
        for paragraph in redact(str(text)).splitlines() or [""]:
            parts = []
            current = ""
            for character in paragraph:
                candidate = current + character
                # PyMuPDF's CJK insertion can allocate a full em even for ASCII;
                # use the larger of measured width and the conservative bound.
                if current and max(font.text_length(candidate, fontsize=size), len(candidate) * size) > 505:
                    parts.append(current)
                    current = character
                else:
                    current += character
            parts.append(current)
            for part in parts:
                if y > 790:
                    page = doc.new_page(width=595, height=842)
                    y = 55
                page.insert_text((45, y), part, fontname="china-s", fontsize=size)
                y += size + 8

    line("个人面试复盘报告", 18)
    line("目标岗位：" + target)
    line("面试时间：" + interview_date)
    line("岗位方向：" + (report.get("job_direction") or "未分类"))
    line("生成时间：" + report["generated_at"])
    line("综合评分：" + (str(report["overall_score"]) if report["overall_score"] is not None else "暂无法评估"))
    dims = report["dimensions"]
    if all(dims[key]["score"] is not None for key in LABELS):
        center, radius = (290, y + 90), 70
        for i in range(6):
            angle = -math.pi / 2 + i * math.pi / 3
            end = (center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle))
            page.draw_line(center, end, color=(0.7, 0.75, 0.8), width=0.5)
            page.insert_text((center[0] + (radius + 20) * math.cos(angle) - 18,
                              center[1] + (radius + 20) * math.sin(angle)),
                             list(LABELS.values())[i], fontname="china-s", fontsize=8)
        points = []
        for i, key in enumerate(LABELS):
            angle = -math.pi / 2 + i * math.pi / 3
            value = dims[key]["score"] / 100
            points.append((center[0] + radius * value * math.cos(angle), center[1] + radius * value * math.sin(angle)))
        for i in range(6):
            page.draw_line(points[i], points[(i + 1) % 6], color=(0.18, 0.37, 0.7), width=2)
        y += 185
    else:
        line("部分能力证据不足，雷达图暂不绘制。")
    line("能力分析", 15)
    for key, label in LABELS.items():
        item = dims[key]
        line(f"{label}：{item['score'] if item['score'] is not None else '暂无法评估'}")
        line("依据：" + item["reason"])
        for evidence in item["evidence"]:
            line(f"第 {evidence['round']} 题：{evidence['quote']}")
    line("综合评价", 15)
    line(report["summary"])
    for title, field in (("优势", "strengths"), ("短板", "weaknesses"), ("重点改进", "priorities"), ("成长建议", "advice")):
        line(title, 14)
        for value in report[field]:
            line("· " + value)
    line("历史变化：" + history)
    line("逐题复盘", 15)
    for item in sorted(report["rounds"], key=lambda value: value["round"]):
        line(f"第 {item['round']} 题：{item['question']}", 13)
        for title, key in (("原始回答", "answer"), ("问题分析", "analysis"), ("优化示范", "example"), ("优化理由", "rationale")):
            line(title + "：" + item[key])
    content = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return content
