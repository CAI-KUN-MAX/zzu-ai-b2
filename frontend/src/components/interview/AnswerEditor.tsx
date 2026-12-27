import { useRef } from "react";
import { ArrowUp, CircleAlert, Mic, Square } from "lucide-react";
import { ANSWER_MAX, ANSWER_MIN } from "../../api/interviews";
import type { useSpeechRecognition } from "../../lib/useSpeechRecognition";
import { Button } from "../ui";
import type { InterviewController } from "./useInterview";

interface Props {
  interview: InterviewController;
  speech: ReturnType<typeof useSpeechRecognition>;
}

function SpeechHint({ speech, busy, onText }: Pick<Props, "speech"> & { busy: boolean; onText: () => void }) {
  if (speech.failed) return (
    <div role="alert" className="iv-error">
      <p>{speech.lastError}</p>
      <div className="iv-actions">
        <Button size="sm" variant="secondary" onClick={speech.start} disabled={busy}>重试语音识别</Button>
        <Button size="sm" variant="link" onClick={onText}>改用文字输入</Button>
      </div>
    </div>
  );

  return (
    <p className="iv-note" role="status">
      {!speech.supported ? "浏览器不支持语音识别，请打字作答。"
        : speech.status === "listening" ? (
          <><strong>正在识别{speech.interim ? `「${speech.interim}」` : "…"}</strong> 转写后请核对文字并手动提交。</>
        ) : speech.hint ?? "语音由浏览器转写，可能使用在线服务。本站不保存录音，文字需手动提交。"}
    </p>
  );
}

export function AnswerEditor({ interview, speech }: Props) {
  const { words, answer, setAnswer, pending, canSubmit, submit, failure, restart } = interview;
  const input = useRef<HTMLTextAreaElement>(null);
  const busy = pending === "submit";
  const over = words > ANSWER_MAX;
  const hint = over ? `请删减 ${words - ANSWER_MAX} 字`
    : words < ANSWER_MIN ? words ? `还需 ${ANSWER_MIN - words} 字` : `至少 ${ANSWER_MIN} 字`
    : `${words.toLocaleString("zh-CN")} / ${ANSWER_MAX.toLocaleString("zh-CN")}`;

  function submitText() {
    if (!canSubmit) return;
    speech.stop();
    void submit();
  }

  return (
    <div className="iv-answer">
      <div className="iv-editor" data-invalid={over}>
        <label htmlFor="interview-answer" className="sr-only">你的回答</label>
        <textarea
          id="interview-answer"
          ref={input}
          value={answer}
          readOnly={busy}
          spellCheck={false}
          rows={4}
          placeholder="写下你的回答，试着讲清做法、判断和结果。"
          aria-describedby="iv-length"
          aria-invalid={over}
          aria-keyshortcuts="Control+Enter Meta+Enter"
          onChange={(event) => setAnswer(event.currentTarget.value)}
          onKeyDown={(event) => {
            if (!event.nativeEvent.isComposing && event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
              event.preventDefault();
              submitText();
            }
          }}
        />
        <div className="iv-controls">
          <Button
            variant="secondary"
            className="iv-speech"
            disabled={busy || !speech.supported || failure?.expired}
            onClick={speech.toggle}
            aria-pressed={speech.listening}
            title={!speech.supported ? "浏览器不支持语音识别" : speech.listening ? "停止语音识别" : "开始语音识别（简体中文）"}
          >
            {speech.listening ? <Square size={14} fill="currentColor" /> : <Mic size={17} />}
            {speech.listening ? "停止识别" : "语音输入"}
          </Button>
          <span id="iv-length" className="iv-count">{hint}</span>
          <Button
            onClick={submitText}
            disabled={!canSubmit}
            loading={busy}
            title="按 Ctrl 或 Command 加回车键提交"
          >
            {busy ? "生成反馈" : <>提交回答<ArrowUp size={17} /></>}
          </Button>
        </div>
      </div>
      {failure && (
        <div className="iv-error" role="alert">
          <p><CircleAlert size={17} /> {failure.message}</p>
          {(failure.expired || failure.conflict) && (
            <Button variant="secondary" size="sm" onClick={restart}>重新开始</Button>
          )}
        </div>
      )}
      <SpeechHint speech={speech} busy={busy || !!failure?.expired} onText={() => {
        speech.reset();
        input.current?.focus();
      }} />
    </div>
  );
}
