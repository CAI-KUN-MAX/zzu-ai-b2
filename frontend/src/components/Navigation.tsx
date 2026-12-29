import { useEffect, useRef, useState } from "react";
import {
  BriefcaseBusiness,
  ChartNoAxesColumn,
  Check,
  CircleUserRound,
  Clock3,
  House,
  MessagesSquare,
  Sprout,
  LogOut,
  Monitor,
  Moon,
  Sun,
  SunMoon,
} from "lucide-react";
import { IS_MOCK_MODE } from "../api/http";
import type { AuthState } from "../lib/useAuth";
import { useTheme } from "../lib/useTheme";
import { Button } from "./ui";
import "../styles/navigation.css";

const links = [
  { id: "home", title: "首页", icon: House },
  { id: "jobs", title: "选择岗位", icon: BriefcaseBusiness },
  { id: "result", title: "匹配结果", icon: ChartNoAxesColumn },
  { id: "interview", title: "模拟面试", icon: MessagesSquare },
  { id: "growth", title: "成长中心", icon: Sprout },
  { id: "records", title: "历史记录", icon: Clock3 },
] as const;
export type Route = (typeof links)[number]["id"];

const appearances = [
  { id: "light", title: "浅色", icon: Sun },
  { id: "dark", title: "深色", icon: Moon },
  { id: "system", title: "跟随系统", icon: Monitor },
] as const;

function ThemeSwitcher({ close, theme, select }: ReturnType<typeof useTheme> & { close: () => void }) {
  return (
    <div className="nav-popover" role="group" aria-label="选择外观">
      {appearances.map(({ id, title, icon: Icon }) => (
        <button
          key={id}
          aria-pressed={theme === id}
          onClick={() => {
            select(id);
            close();
          }}
        >
          <Icon size={17} />
          {title}
          {theme === id && <Check className="theme-check" size={17} />}
        </button>
      ))}
    </div>
  );
}

interface Props {
  current: Route;
  navigate: (next: Route) => void;
  auth: AuthState;
  onLogin: () => void;
  onLogout: () => void;
}
export function Navigation({ current, navigate, auth, onLogin, onLogout }: Props) {
  const appearance = useTheme();
  const [popup, setPopup] = useState<"theme" | "account" | null>(null);
  const controls = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLButtonElement | null>(null);
  const closePopup = () => {
    setPopup(null);
    opener.current?.focus({ preventScroll: true });
  };
  useEffect(() => {
    if (!popup) return;
    const outside = (event: Event) => {
      if (!controls.current?.contains(event.target as Node)) setPopup(null);
    };
    const key = (event: KeyboardEvent) => {
      if (event.key === "Escape") closePopup();
    };
    document.addEventListener("keydown", key);
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    return () => {
      document.removeEventListener("keydown", key);
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
    };
  }, [popup]);
  const linksView = (
    <nav aria-label="主导航" className="nav-links">
      {links.map(({ id, title, icon: Icon }) => (
        <button key={id} aria-current={current === id ? "page" : undefined} onClick={() => navigate(id)}>
          <Icon size={21} aria-hidden />
          {title}
        </button>
      ))}
    </nav>
  );

  return (
    <>
      <a
        href="#main-content"
        className="skip-link"
        onClick={(event) => {
          event.preventDefault();
          document.getElementById("main-content")?.focus();
        }}
      >
        跳到主要内容
      </a>
      <header className="nav-bar">
        <div className="nav-shell">
          <div className="nav-brand">
            <button onClick={() => navigate("home")} aria-label="Offer 首页">
              <img src="/favicon.svg" width="31" height="31" alt="" />
              Offer
            </button>
            {IS_MOCK_MODE && <span className="demo-label">演示数据</span>}
          </div>
          <div className="nav-desktop">{linksView}</div>
          <div className="nav-controls" ref={controls}>
            <Button
              size="icon"
              variant="ghost"
              aria-label="切换外观"
              aria-expanded={popup === "theme"}
              onClick={(e) => {
                opener.current = e.currentTarget;
                setPopup(popup === "theme" ? null : "theme");
              }}
            >
              <SunMoon size={21} />
            </Button>
            {popup === "theme" && <ThemeSwitcher {...appearance} close={closePopup} />}
            {auth.user ? (
              <>
                <button
                  className="nav-avatar"
                  aria-label="账号菜单"
                  aria-expanded={popup === "account"}
                  onClick={(e) => {
                    opener.current = e.currentTarget;
                    setPopup(popup === "account" ? null : "account");
                  }}
                >
                  {auth.user.username[0].toUpperCase()}
                </button>
                {popup === "account" && (
                  <div className="nav-popover account-popover">
                    <strong>{auth.user.username}</strong>
                    <p>仅显示此账号在本机的记录</p>
                    <button
                      onClick={() => {
                        closePopup();
                        navigate("records");
                      }}
                    >
                      <Clock3 size={17} />
                      历史记录
                    </button>
                    <button
                      onClick={() => {
                        closePopup();
                        onLogout();
                      }}
                    >
                      <LogOut size={17} />
                      退出登录
                    </button>
                  </div>
                )}
              </>
            ) : IS_MOCK_MODE && (
              <button
                className="nav-login"
                onClick={() => {
                  setPopup(null);
                  onLogin();
                }}
              >
                <CircleUserRound size={21} />
                登录
              </button>
            )}
          </div>
        </div>
      </header>
      <div className="nav-mobile">{linksView}</div>
    </>
  );
}
