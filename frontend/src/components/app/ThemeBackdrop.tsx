"use client";

import { usePathname } from "next/navigation";
import { useEffect, useState, type CSSProperties } from "react";

/**
 * 自定义背景：在页面最底层自己画一整块背景，中间是这一页的主背景（聊天 / 玩法 / 设置），
 * 左边两条窄带分别是侧边栏和列表（人物列表 / 设置列表）的背景。每一块都可以是图片或视频，
 * 按区域铺满（cover：比例不同时裁掉边缘，不拉伸变形）。
 *
 * 只要有任何一块背景被自定义，就在 <html> 上标 `data-eid-bg="on"`，globals.css 据此把页面容器调成透明，
 * 让底图透上来；一块都没有时不标，界面保持原样（浅色、深色模式都正常）。
 */

type SlotFile = { url: string; version: number; video?: boolean };
type Slots = Record<string, SlotFile | null>;

/** 会画在界面底下的几块；封面和图标不在这里。 */
const BACKDROP_SLOTS = ["chat", "list", "settings", "settings_list", "sidebar", "play"] as const;

/** 最左侧导航栏的宽度（AppNav 的 w-18）。 */
const RAIL = 72;
/** 设置一级列表的宽度（settings/layout.tsx 的 w-80）。 */
const SETTINGS_LIST = 320;

export function ThemeBackdrop() {
  const [slots, setSlots] = useState<Slots>({});
  const pathname = usePathname() ?? "";
  const isPlay = pathname.startsWith("/play");
  const isSettings = pathname.startsWith("/settings");
  const [chatBox, setChatBox] = useState<{ left: number; width: number } | null>(null);
  const isActive = BACKDROP_SLOTS.some((slot) => slots[slot]);
  // 窄窗口（< 768px）没有左侧导航栏和并排的列表：只画这一页的主背景，铺满整个窗口
  const [isWide, setIsWide] = useState(true);
  useEffect(() => {
    const query = window.matchMedia("(min-width: 768px)");
    const update = () => setIsWide(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  // 量出右侧对话区的真实位置，把聊天背景限制在里面（拖动列表宽度、改窗口大小都会跟着变）
  useEffect(() => {
    if (isSettings || isPlay) return;
    const measure = () => {
      const panel = document.querySelector('[data-eid="chat"], #content');
      const rect = panel ? panel.getBoundingClientRect() : null;
      if (rect && rect.width > 0) {
        const next = { left: Math.round(rect.left), width: Math.round(rect.width) };
        setChatBox((old) => (old && old.left === next.left && old.width === next.width ? old : next));
      }
    };
    measure();
    const timer = setInterval(measure, 1000);
    window.addEventListener("resize", measure);
    return () => {
      clearInterval(timer);
      window.removeEventListener("resize", measure);
    };
  }, [pathname, isSettings, isPlay]);

  // 开屏先把角色头像下载并解码好：列表一出来就是熟的图，不会先卡一下再一张张冒出来
  useEffect(() => {
    let cancelled = false;
    fetch("/api/characters")
      .then((r) => r.json())
      .then((list) => {
        if (cancelled || !Array.isArray(list)) return;
        for (const c of list) {
          const url = c && c.avatar_url;
          if (!url) continue;
          const img = new Image();
          img.decoding = "async";
          img.src = url;
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let stopped = false;
    const load = () => {
      fetch("/api/local/theme")
        .then((r) => r.json())
        .then((data) => {
          if (stopped) return;
          const next: Slots = (data && data.slots) || {};
          // 内容没变就不换对象，视频不会因为每 5 秒的轮询重新加载
          setSlots((old) => (JSON.stringify(old) === JSON.stringify(next) ? old : next));
        })
        .catch(() => {});
    };
    load();
    const timer = setInterval(load, 5000);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    const root = document.documentElement;
    if (isActive) root.dataset.eidBg = "on";
    else delete root.dataset.eidBg;
  }, [isActive]);

  if (!isActive) return null;

  const main = isPlay ? "play" : isSettings ? "settings" : "chat";
  const list = isPlay || !isWide ? null : isSettings ? "settings_list" : "list";
  const listWidth = isSettings ? SETTINGS_LIST : "var(--list-width, 320px)";
  const mainBox: CSSProperties = !isWide
    ? { left: 0, right: 0 }
    : isPlay || isSettings || !chatBox
      ? { left: isPlay ? RAIL : isSettings ? RAIL + SETTINGS_LIST : 0, right: 0 }
      : { left: chatBox.left, width: chatBox.width };

  return (
    <div id="__eid_backdrop" aria-hidden>
      <Layer name="main" file={slots[main]} style={{ top: 0, bottom: 0, ...mainBox }} />
      {isWide && <Layer name="sidebar" file={slots.sidebar} style={{ left: 0, top: 0, bottom: 0, width: RAIL }} />}
      {list && <Layer name="list" file={slots[list]} style={{ left: RAIL, top: 0, bottom: 0, width: listWidth }} />}
    </div>
  );
}

/** 一块背景：没有自定义时什么都不画（透出页面本来的底色），图片用 CSS 背景，视频静音循环播放。 */
function Layer({ name, file, style }: { name: string; file: SlotFile | null | undefined; style: CSSProperties }) {
  const className = `__eid_layer __eid_${name}`;
  if (!file) return <div className={className} style={style} />;
  const src = `${file.url}${file.url.includes("?") ? "&" : "?"}v=${file.version}`;
  if (file.video) {
    return (
      <div className={className} style={style}>
        <video
          key={src}
          src={src}
          autoPlay
          muted
          loop
          playsInline
          style={{ width: "100%", height: "100%", objectFit: "cover", display: "block" }}
        />
      </div>
    );
  }
  return <div className={className} style={{ ...style, backgroundImage: `url("${src}")` }} />;
}
