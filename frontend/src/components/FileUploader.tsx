import { useRef, useState, type DragEvent, type ReactNode, type Ref } from "react";
import {
  ArrowDownToLine, CheckCircle2, CircleAlert, FileImage, FileText,
  Image, LoaderCircle, RefreshCw, Upload, X,
} from "lucide-react";
import { DOCUMENT_ACCEPT, IMAGE_ACCEPT, fileKindOf, fileTypeLabel } from "../api/resumes";
import type { ResumeUpload } from "../lib/useResumeUpload";
import { Button, Dialog, useToast } from "./ui";
import { ResumeParseViewer } from "./ResumeParseViewer";
import "../styles/upload.css";

interface FileUploaderProps {
  upload: ResumeUpload;
  disabled?: boolean;
  triggerRef?: Ref<HTMLButtonElement>;
  /** 有标题时把整个首屏作为投放区，岗位库仅用紧凑版。 */
  heading?: ReactNode;
  primary?: ReactNode;
  secondary?: ReactNode;
}

function FileSummary({ upload }: { upload: ResumeUpload }) {
  const { file, resume, uploading, parsing, error, item } = upload;
  const name = file?.name || resume?.name || item?.name;
  const image = name && fileKindOf(name) === "image";
  const label = name && fileTypeLabel(name);
  const review = resume?.status === "need_review";
  let state = review ? "建议核对原文" : "解析完成";
  if (error) state = "简历不可用";
  else if (uploading) state = "正在上传简历…";
  else if (parsing) state = "正在解析简历…";

  return (
    <div className="resume-summary" role="status" aria-atomic="true">
      <span className="resume-file-icon" data-kind={label} aria-hidden="true">
        {image ? <FileImage /> : <FileText />}
        {label && <b>{label}</b>}
      </span>
      <span className="resume-file-name">
        {name && <strong title={name}>{name}</strong>}
        <span className={review || error ? "is-warning" : ""}>
          {upload.busy ? <LoaderCircle className="animate-spin" size={15} /> :
            review || error ? <CircleAlert size={15} /> : <CheckCircle2 size={15} />}
          <span key={state} className="fade-in">{state}</span>
          {resume && item && Number.isFinite(item.chars) && ` · ${item.chars.toLocaleString("zh-CN")} 字`}
          {file && !resume && ` · ${Math.max(1, Math.round(file.size / 1024))} KB`}
        </span>
      </span>
    </div>
  );
}

function WeChatHelp() {
  const toast = useToast();
  const [showUrl, setShowUrl] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(window.location.href);
      toast("已复制链接");
    } catch {
      setShowUrl(true);
    }
  }
  return (
    <p className="upload-wechat">
      微信中如果无法选择文档，请用系统浏览器打开。
      {showUrl ? <span>{window.location.href}</span> : <button type="button" onClick={copy}>复制链接</button>}
    </p>
  );
}

export function FileUploader({ upload, disabled, heading, primary, secondary, triggerRef }: FileUploaderProps) {
  const input = useRef<HTMLInputElement>(null);
  const docInput = useRef<HTMLInputElement>(null);
  const imageInput = useRef<HTMLInputElement>(null);
  const [chooseType, setChooseType] = useState(false);
  const [confirmRemoval, setConfirmRemoval] = useState(false);
  const [dragging, setDragging] = useState(false);
  const { resume, busy, validationError, error, file, retry, retryLabel } = upload;
  const locked = disabled || busy;
  const hasFile = !!resume || !!file || !!upload.taskId;
  const weChat = /MicroMessenger/i.test(navigator.userAgent);

  function choose() {
    // 部分移动浏览器会把混合 accept 直接映射到相册，单独给出文档入口。
    if (weChat || /Android|iPhone|iPad/i.test(navigator.userAgent)) setChooseType(true);
    else input.current?.click();
  }

  function receive(target: HTMLInputElement) {
    const files = Array.from(target.files ?? []);
    target.value = "";
    if (!files.length || locked) return;
    setChooseType(false);
    void upload.accept(files);
  }

  function dragOver(event: DragEvent) {
    if (!event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = locked ? "none" : "copy";
    if (!locked) setDragging(true);
  }

  const pick = (
    <Button
      variant={hasFile ? "link" : heading ? "primary" : "secondary"}
      size={hasFile ? "sm" : heading ? "lg" : "md"}
      disabled={locked}
      onClick={choose}
      className="resume-pick" ref={triggerRef}
    >
      {!hasFile && <Upload size={heading ? 20 : 17} />}
      {hasFile ? "更换简历" : "上传简历"}
    </Button>
  );

  return (
    <section
      className={`file-uploader ${heading ? "hero-uploader" : "compact-uploader"}`}
      aria-label="用于匹配的简历"
      onDragEnter={dragOver}
      onDragOver={dragOver}
      onDragLeave={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false);
      }}
      onDrop={(event) => {
        event.preventDefault();
        setDragging(false);
        if (!locked) void upload.accept(Array.from(event.dataTransfer.files));
      }}
    >
      {heading}
      <input type="file" hidden ref={input} aria-label="选择简历文件"
        accept={`${DOCUMENT_ACCEPT},${IMAGE_ACCEPT}`} onChange={(e) => receive(e.target)} />
      {hasFile && (
        <div className="resume-file fade-in">
          <FileSummary upload={upload} />
          {!busy && pick}
          {!busy && <Button variant="ghost" size="icon" disabled={disabled}
            aria-label="移除简历" onClick={() => setConfirmRemoval(true)}><X size={16} /></Button>}
        </div>
      )}
      {(validationError || error) && (
        <div className="upload-error fade-in" role="alert">
          <span>{validationError || error}</span>
          {retry && <Button variant="link" size="sm" onClick={retry} disabled={locked}>
            <RefreshCw size={15} />{retryLabel}
          </Button>}
        </div>
      )}
      {resume && (
        <p className="upload-privacy">简历仅用于本次匹配与面试练习，保存在当前浏览器会话对应的服务端记录中，不会公开展示。</p>
      )}
      {resume && <ResumeParseViewer resumeId={resume.resumeId} />}
      {resume?.status === "need_review" && (
        <p className="upload-warning">解析结果建议人工核对。请查看解析原文，确认关键经历没有遗漏。</p>
      )}
      {(!hasFile || primary || secondary) && (
        <div className="upload-actions">
          {!hasFile ? pick : primary}
          {secondary}
        </div>
      )}
      {!hasFile && <p className="upload-types">
        <span>可拖入 </span>PDF、DOCX、PNG 或 JPG，最大 15 MB
      </p>}
      {weChat && <WeChatHelp />}
      {dragging && (
        <div className="upload-drop fade-in" role="status">
          <ArrowDownToLine size={32} />
          <strong>松开以{hasFile ? "更换" : "上传"}简历</strong>
          <span>一次上传一份，最大 15 MB</span>
        </div>
      )}
      {chooseType && (
        <Dialog size="sm" title="选择简历文件" onClose={() => setChooseType(false)}>
          <div className="resume-type-picker">
            <Button variant="secondary" onClick={() => docInput.current?.click()}>
              <FileText size={18} />选择文档 · PDF / DOCX
            </Button>
            <Button variant="secondary" onClick={() => imageInput.current?.click()}>
              <Image size={18} />选择照片 · PNG / JPG
            </Button>
            <input type="file" hidden ref={docInput} accept={DOCUMENT_ACCEPT}
              aria-label="选择简历文档" onChange={(e) => receive(e.target)} />
            <input type="file" hidden ref={imageInput} accept={IMAGE_ACCEPT}
              aria-label="选择简历照片" onChange={(e) => receive(e.target)} />
          </div>
        </Dialog>
      )}
      {confirmRemoval && (
        <Dialog size="sm" title="移除这份简历？" onClose={() => setConfirmRemoval(false)}
          footer={<>
            <Button variant="secondary" onClick={() => setConfirmRemoval(false)}>取消</Button>
            <Button variant="danger" onClick={() => { upload.remove(); setConfirmRemoval(false); }}>移除</Button>
          </>}>
          这里只会移除当前选择，已有的匹配记录会保留。
        </Dialog>
      )}
    </section>
  );
}
