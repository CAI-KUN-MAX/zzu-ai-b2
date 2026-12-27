import {
  createContext,
  forwardRef,
  useCallback,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type CSSProperties,
  type InputHTMLAttributes,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { CheckCircle2, Inbox, LoaderCircle, X } from "lucide-react";
import { useLayerBack } from "../lib/useLayerBack";
import "../styles/ui.css";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "secondary" | "ghost" | "link" | "danger";
  size?: "sm" | "md" | "lg" | "icon";
  loading?: boolean;
}
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { children, variant = "primary", size = "md", loading, disabled, className = "", type = "button", ...rest },
  ref,
) {
  return (
    <button
      {...rest}
      ref={ref}
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={`ui-button ui-${variant} ui-${size} ${className}`}
    >
      {loading && <LoaderCircle className="animate-spin" size={18} aria-hidden />}
      {children}
    </button>
  );
});

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(function Input(
  { className = "", ...rest },
  ref,
) {
  return <input {...rest} ref={ref} className={`ui-input ${className}`} />;
});

interface DialogProps {
  title: string;
  children: ReactNode;
  onClose: () => void;
  size?: "sm" | "md" | "lg";
  className?: string;
  footer?: ReactNode;
  busy?: boolean;
}
export function Dialog({ title, children, onClose, size = "md", className = "", footer, busy }: DialogProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  const id = useId();
  const [closing, setClosing] = useState(false);
  const dismiss = () => {
    if (!busy) setClosing(true);
  };
  useLayerBack(true, dismiss);
  useLayoutEffect(() => {
    const node = dialog.current!;
    node.showModal();
    node.querySelector<HTMLElement>("[data-autofocus]")?.focus();
    return () => node.close();
  }, []);
  useEffect(() => {
    if (!closing) return;
    const delay = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 160;
    const timer = window.setTimeout(() => closeRef.current(), delay);
    return () => clearTimeout(timer);
  }, [closing]);

  return createPortal(
    <dialog
      ref={dialog}
      aria-labelledby={id}
      className={`ui-dialog ui-dialog-${size} ${className}`}
      data-closing={closing || undefined}
      onCancel={(event) => {
        event.preventDefault();
        dismiss();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) dismiss();
      }}
    >
      <div className="ui-dialog-frame">
        <header>
          <h2 id={id}>{title}</h2>
          <Button size="icon" variant="secondary" aria-label="关闭" disabled={busy} onClick={dismiss}>
            <X size={18} />
          </Button>
        </header>
        <div className="ui-dialog-body">{children}</div>
        {footer && <footer>{footer}</footer>}
      </div>
    </dialog>,
    document.body,
  );
}

export function Skeleton({ className = "", style }: { className?: string; style?: CSSProperties }) {
  return <span className={`ui-skeleton ${className}`} style={style} aria-hidden />;
}

interface EmptyStateProps {
  icon?: ReactNode;
  title: string;
  description?: ReactNode;
  children?: ReactNode;
}
export function EmptyState({ icon, title, description, children }: EmptyStateProps) {
  return (
    <div className="ui-empty">
      <div className="ui-empty-icon">{icon ?? <Inbox size={36} aria-hidden />}</div>
      <h2>{title}</h2>
      {description && <p>{description}</p>}
      {children}
    </div>
  );
}

interface ProgressRingProps {
  value: number;
  size?: number;
  color?: string;
  label?: string;
  children?: ReactNode;
}
export function ProgressRing({
  value,
  size = 112,
  color = "var(--accent)",
  label = "匹配度",
  children,
}: ProgressRingProps) {
  const score = Math.min(100, Math.max(0, value));
  return (
    <div
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={score}
      className="ui-ring num"
      style={{ width: size, height: size }}
    >
      <svg viewBox="0 0 100 100" aria-hidden fill="none" strokeWidth="8" style={{ color }}>
        <circle cx="50" cy="50" r="45" stroke="currentColor" opacity=".13" />
        <circle
          className="ui-ring-arc"
          cx="50"
          cy="50"
          r="45"
          stroke="currentColor"
          pathLength="100"
          strokeLinecap={score ? "round" : "butt"}
          strokeDasharray="100"
          strokeDashoffset={100 - score}
        />
      </svg>
      {children ?? <strong style={{ fontSize: size * 0.32 }}>{value}</strong>}
    </div>
  );
}

const ToastContext = createContext<(message: string) => void>(() => {});
export const useToast = () => useContext(ToastContext);
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<{ message: string } | null>(null);
  const notify = useCallback((message: string) => setToast({ message }), []);
  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 3000);
    return () => window.clearTimeout(timer);
  }, [toast]);
  return (
    <ToastContext.Provider value={notify}>
      {children}
      <div role="status" className="ui-toasts">
        {toast && (
          <div className="ui-toast fade-in">
            <CheckCircle2 size={18} aria-hidden />
            {toast.message}
          </div>
        )}
      </div>
    </ToastContext.Provider>
  );
}
