import {
  AppWindow, Atom, Braces, BriefcaseBusiness, Building2, ChartNoAxesCombined,
  Cpu, FlaskConical, GraduationCap, Languages, Layers3, Leaf, PenTool,
  Smartphone, type LucideIcon,
} from "lucide-react";
import type { Job, JobCategory } from "../types";

type Glyph = [LucideIcon, "blue" | "teal" | "indigo" | "coral" | "green" | "amber"];
const categories: Record<JobCategory, Glyph> = {
  计算机: [Braces, "blue"],
  电子机械: [Cpu, "indigo"],
  土木建筑: [Building2, "amber"],
  化工材料: [Atom, "teal"],
  生物医药: [FlaskConical, "indigo"],
  经管财会: [BriefcaseBusiness, "coral"],
  文法教育: [GraduationCap, "blue"],
  外语传播: [Languages, "teal"],
  艺术设计: [PenTool, "coral"],
  农林环境: [Leaf, "green"],
};

function glyphFor(job: Job): Glyph {
  if (/数据|分析|可视化/.test(job.title)) return [ChartNoAxesCombined, "teal"];
  if (/小程序|移动端|Android|iOS/i.test(job.title)) return [Smartphone, "green"];
  if (/全栈|平台|架构/.test(job.title)) return [Layers3, "indigo"];
  if (/Web/i.test(job.title)) return [AppWindow, "amber"];
  return categories[job.category] ?? [BriefcaseBusiness, "blue"];
}

/** 只表达岗位方向，避免把首字图形误解为招聘方的商标。 */
export function JobGlyph({ job }: { job: Job }) {
  const [Icon, tone] = glyphFor(job);
  return <span className="job-glyph" data-tone={tone} aria-hidden="true"><Icon /></span>;
}

export function cityLabel(cities: string[]) {
  return cities.length > 2 ? `${cities[0]}等 ${cities.length} 城` : cities.join(" / ");
}
