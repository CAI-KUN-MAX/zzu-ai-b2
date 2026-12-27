import { useState } from "react";
import { Button, Dialog, Input } from "./ui";
import { ApiError } from "../api/http";
import { PASSWORD_MAX, PASSWORD_MIN, USERNAME_PATTERN, normalizeUsername, type AuthUser } from "../api/auth";
import { IS_MOCK_MODE } from "../api/http";

type Mode = "login" | "register";

interface AuthDialogProps {
  initialMode?: Mode;
  onLogin: (username: string, password: string) => Promise<AuthUser | null>;
  onRegister: (username: string, password: string) => Promise<AuthUser | null>;
  onClose: () => void;
  onSuccess: (user: AuthUser) => void;
}

/** 后端错误码 → 用户能看懂的话；没匹配上的走兜底 */
function describeError(err: unknown, mode: Mode): string {
  if (err instanceof ApiError) {
    if (err.status === null) return "网络好像不通，检查一下再试。";
    if (err.status === 401) return mode === "login" ? "用户名或密码不对。" : "注册后自动登录失败，请重试。";
    if (err.status === 409) return "这个用户名已经被占用了，换一个试试。";
    if (err.status === 422) return err.message || "用户名或密码不符合要求。";
    if (err.status === 429) return "尝试太频繁了，等一会儿再试。";
    if (err.status === 404 || err.status === 501) return "登录服务还没开放，目前可以继续以游客身份使用。";
    if (err.status >= 500) return "服务暂时不可用，稍后再试。";
    return err.message || `请求失败（HTTP ${err.status}）`;
  }
  return err instanceof Error ? err.message : "出了点问题，请重试。";
}

/**
 * 登录 / 注册弹窗。
 * 和 JD 弹窗一样挂到 body：外层玻璃外壳的 backdrop-filter 会让 fixed 失效。
 */
export function AuthDialog({
  initialMode = "login",
  onLogin,
  onRegister,
  onClose,
  onSuccess,
}: AuthDialogProps) {
  const [mode, setMode] = useState<Mode>(initialMode);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  function switchMode(next: Mode) {
    if (submitting) return;
    setMode(next);
    setError(null);
    setPassword("");
    setConfirm("");
  }

  function validate(): string | null {
    const name = normalizeUsername(username);
    if (!name) return "请填写用户名。";
    if (!USERNAME_PATTERN.test(name)) return "用户名要 4–20 位，只能用字母、数字和下划线。";
    if (password.length < PASSWORD_MIN) return `密码至少 ${PASSWORD_MIN} 位。`;
    if (password.length > PASSWORD_MAX) return `密码最多 ${PASSWORD_MAX} 位。`;
    if (mode === "register" && confirm !== password) return "两次输入的密码不一致。";
    return null;
  }

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (submitting) return;
    const invalid = validate();
    if (invalid) {
      setError(invalid);
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      const user =
        mode === "login"
          ? await onLogin(normalizeUsername(username), password)
          : await onRegister(normalizeUsername(username), password);
      if (user) onSuccess(user);
    } catch (err) {
      setError(describeError(err, mode));
    } finally {
      setSubmitting(false);
    }
  }

  const login = mode === "login";
  return (
    <Dialog title={login ? "登录 Offer" : "注册新账号"} size="sm" onClose={onClose} busy={submitting}>
      <form className="auth-form" onSubmit={handleSubmit}>
        <div className="auth-tabs">
          <button type="button" aria-pressed={login} onClick={() => switchMode("login")}>
            登录
          </button>
          <button type="button" aria-pressed={!login} onClick={() => switchMode("register")}>
            注册
          </button>
        </div>
        {IS_MOCK_MODE && <p>演示模式仅按用户名切换本地记录，不验证或保存密码。请使用示例密码。</p>}
        <label>
          用户名
          <Input
            data-autofocus
            name="username"
            autoComplete="username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            maxLength={20}
            placeholder="4–20 位字母、数字或下划线"
            disabled={submitting}
          />
        </label>
        <label>
          密码
          <Input
            name="password"
            type="password"
            autoComplete={login ? "current-password" : "new-password"}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            maxLength={PASSWORD_MAX}
            placeholder="8–128 位，区分大小写"
            disabled={submitting}
          />
        </label>
        {!login && (
          <label>
            确认密码
            <Input
              name="confirm"
              type="password"
              autoComplete="new-password"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              maxLength={PASSWORD_MAX}
              placeholder="再次输入密码"
              disabled={submitting}
            />
          </label>
        )}
        {error && <p role="alert">{error}</p>}
        <p>
          {login ? "游客记录会留在本机，不会合并到账号中。" : "请妥善保存账号信息，暂不支持自助找回密码。"}
        </p>
        <Button type="submit" loading={submitting}>
          {login ? "登录" : "注册并登录"}
        </Button>
      </form>
    </Dialog>
  );
}
