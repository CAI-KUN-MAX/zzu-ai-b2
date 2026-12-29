import { useState } from "react";
import { getResumeText } from "../api/resumes";
import { Button, Dialog } from "./ui";

export function ResumeParseViewer({ resumeId, label = "查看解析原文" }: { resumeId?: string; label?: string }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function show() {
    if (!resumeId) return;
    setOpen(true);
    setLoading(true);
    setError("");
    try {
      const result = await getResumeText(resumeId);
      setText(result.text);
    } catch (err) {
      setError(err instanceof Error ? err.message : "暂时无法读取解析原文");
    } finally {
      setLoading(false);
    }
  }

  if (!resumeId) return null;
  return (
    <>
      <Button variant="link" size="sm" onClick={() => void show()}>{label}</Button>
      {open && (
        <Dialog title="解析原文" onClose={() => setOpen(false)}>
          {loading ? <p role="status">正在读取解析原文…</p> : error ? <p role="alert">{error}</p> : (
            <pre className="resume-parse-text">{text || "这份简历暂时没有可查看的提取文本。"}</pre>
          )}
        </Dialog>
      )}
    </>
  );
}

export function displayInterviewQuestion(text?: string) {
  return (text || "").replace(/^【备用题】/, "").trim();
}
