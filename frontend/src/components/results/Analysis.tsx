import { ChevronDown, CircleCheck, CircleDashed, Info } from "lucide-react";
import type { EmbeddingStatus, JobMatchItem, SkillAssessment } from "../../types";
import { DimensionBars } from "../report/DimensionBars";
import { isAnalyzing, isSample, noReportReason, scoreCaption, similarityLabel } from "./analysis";

interface AnalysisProps {
  item: JobMatchItem;
  embedding?: EmbeddingStatus;
}

function KeywordGroup({ words, matched }: { words: string[]; matched?: boolean }) {
  return (
    <div className={matched ? "match-hits" : "match-misses"}>
      <h4>
        {matched ? <CircleCheck size={17} aria-hidden="true" /> : <CircleDashed size={17} aria-hidden="true" />}
        {matched ? "已命中" : "未命中"}
      </h4>
      {words.length ? (
        <ul>{words.map((word, index) => <li key={index}>{word}</li>)}</ul>
      ) : <p className="report-note">暂无关键词</p>}
    </div>
  );
}

function SkillEvidence({ skills }: { skills: SkillAssessment[] }) {
  return (
    <details className="report-fold">
      <summary>技能证据<ChevronDown size={18} aria-hidden="true" /></summary>
      <p className="report-note">关键词识别范围有限。未找到证据时，请结合原始简历核对。</p>
      {skills.map((skill, index) => (
        <div className="match-skill" key={index}>
          <h4>{skill.skill_name} · {skill.assessment}</h4>
          <dl className="report-evidence">
            <dt>岗位要求</dt><dd>{skill.jd_evidence}</dd>
            <dt>简历原文</dt><dd>{skill.resume_evidence?.join("\n") || "未找到相关表述"}</dd>
          </dl>
        </div>
      ))}
    </details>
  );
}

function ScoreDetails({ item, embedding }: AnalysisProps) {
  const weighted = item.report && !isSample(item) && item.analysis_status === "succeeded";
  return (
    <details className="report-fold">
      <summary>评分说明<ChevronDown size={18} aria-hidden="true" /></summary>
      <div className="match-explanation">
        {!!item.subscores?.length && <p>规则分权重为 {item.subscores.map(part =>
          `${part.label} ${Math.round(part.weight * 100)}%`).join("、")}。</p>}
        {weighted && (
          <p>{scoreCaption(item)}为 {item.score} 分。基础分 {item.stage1_score} 分占 35%，AI 诊断分 {item.report?.overall_score} 分占 65%，加权后取整。</p>
        )}
        {isSample(item) && <p>模拟报告仅展示诊断样例，不参与加权。</p>}
        <p>
          规则分 {item.rule_score ?? "未记录"} 源于技能关键词、字符相似度与学历。基础分 {item.stage1_score} 用于初排，推荐时还可能结合检索相关性和求职意向。
          {item.intent_bonus ? `规则分已计入求职意向加分  ${item.intent_bonus} 分。` : null}
        </p>
        {item.embedding_similarity != null ? (
          <p>
            简历与岗位的内容相近程度{similarityLabel(item.embedding_similarity)}。

          </p>
        ) : embedding === "pending" ? (
          <p>正在比较简历与岗位描述的内容。</p>
        ) : embedding === "disabled" || embedding === "degraded" ? (
          <p>本次未比较内容相近程度。</p>
        ) : null}
        <p>诊断结束后按显示分数降序排列，同分保持原顺序。关键词可能漏识别，请核对原始简历和招聘要求。</p>
      </div>
    </details>
  );
}

export function Analysis({ item, embedding }: AnalysisProps) {
  return (
    <div className="match-analysis">
      {item.reason && (
        <div>
          <h3 className="report-title">匹配理由</h3>
          <p className="match-reason">{item.reason}</p>
        </div>
      )}
      {!item.report && (
        <p className="match-report-status" role="status">
          <Info size={18} aria-hidden="true" />
          <span>{noReportReason(item)}{isAnalyzing(item) ? " 当前展示基础分。" : " 仅提供基础评分。"}</span>
        </p>
      )}
      <div className="match-keywords">
        <KeywordGroup matched words={item.matched ?? []} />
        <KeywordGroup words={item.missing ?? []} />
      </div>
      <DimensionBars
        title="规则分项"
        hint={Number.isFinite(item.stage1_score) ? `基础分 ${item.stage1_score}` : undefined}
        dimensions={item.subscores ?? []}
        className="match-breakdown"
      />
      <div>
        {item.skill_assessments?.length ? <SkillEvidence skills={item.skill_assessments} /> : null}
        <ScoreDetails item={item} embedding={embedding} />
      </div>
    </div>
  );
}
