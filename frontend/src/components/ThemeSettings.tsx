"use client";

import { useEffect, useRef, useState } from "react";

import { LIGHT_TEXT, SplashPreview } from "@/components/SplashPreview";
import { Button } from "@/components/ui/button";

/**
 * 设置「外观」里的自定义主题：给自己喜欢的图片或视频，替换启动画面、聊天背景、
 * 人物列表长条和一层装饰相框。文件存在本机，恢复默认就是把文件删掉。
 */

type Slot = { key: string; title: string; hint: string; formats: string; ratio: string; accept: string };

const IMAGES = "image/*";
const IMAGES_AND_VIDEOS = "image/*,video/mp4,video/webm";

const SLOTS: Slot[] = [
  {
    key: "icon",
    title: "软件图标",
    hint: "窗口和桌面快捷方式的图标",
    formats: "PNG / JPG / WebP（建议正方形）",
    ratio: "1:1（如 512×512）",
    accept: IMAGES,
  },
  {
    key: "splash",
    title: "封面加载",
    hint: "打开软件时的加载画面",
    formats: "JPG / PNG / WebP / GIF / MP4 / WebM",
    ratio: "16:9（如 1920×1080）",
    accept: IMAGES_AND_VIDEOS,
  },
  {
    key: "sidebar",
    title: "侧边栏背景",
    hint: "最左侧「对话 / 玩法 / 设置」那条窄栏（宽 72 像素），所有页面都显示",
    formats: "JPG / PNG / WebP / GIF / MP4 / WebM",
    ratio: "细长竖图，约 1:10（如 144×1440）",
    accept: IMAGES_AND_VIDEOS,
  },
  {
    key: "chat",
    title: "聊天背景",
    hint: "对话页右侧、气泡后面的整块区域",
    formats: "JPG / PNG / WebP / GIF / MP4 / WebM",
    ratio: "接近方形的横图，约 10:9（如 1800×1600）",
    accept: IMAGES_AND_VIDEOS,
  },
  {
    key: "list",
    title: "人物列表背景",
    hint: "对话页左侧整条人物列表的底图（不是每一行）",
    formats: "JPG / PNG / WebP / GIF / MP4 / WebM",
    ratio: "2:5 竖图（如 640×1600）",
    accept: IMAGES_AND_VIDEOS,
  },
  {
    key: "play",
    title: "玩法栏背景",
    hint: "「玩法」页面的整块背景（不含最左窄栏）",
    formats: "JPG / PNG / WebP / GIF / MP4 / WebM",
    ratio: "3:2 横图（如 1800×1200）",
    accept: IMAGES_AND_VIDEOS,
  },
  {
    key: "settings_list",
    title: "设置列表背景",
    hint: "「设置」页左侧分类列表（宽 320 像素）的底图",
    formats: "JPG / PNG / WebP / GIF / MP4 / WebM",
    ratio: "2:5 竖图（如 640×1600）",
    accept: IMAGES_AND_VIDEOS,
  },
  {
    key: "settings",
    title: "设置背景",
    hint: "「设置」页右侧内容区的底图",
    formats: "JPG / PNG / WebP / GIF / MP4 / WebM",
    ratio: "接近方形的横图，约 10:9（如 1800×1600）",
    accept: IMAGES_AND_VIDEOS,
  },
];


type ThemeState = Record<string, { url: string; version: number; video: boolean } | null>;

type SplashStyle = typeof LIGHT_TEXT & { auto: boolean; stand_fade: string; bright?: number | null };
const STYLE_DEFAULTS: SplashStyle = { ...LIGHT_TEXT, auto: true, stand_fade: "1000ms" };

/** 「#rrggbb」或「rgba(r,g,b,a)」拆成取色器认的六位色和透明度（0–1）；认不出的当白色。 */
function splitColor(value: string): { hex: string; alpha: number } {
  const text = (value || "").trim();
  const hex = /^#([0-9a-f]{6})$/i.exec(text);
  if (hex) return { hex: text.toLowerCase(), alpha: 1 };
  const short = /^#([0-9a-f])([0-9a-f])([0-9a-f])$/i.exec(text);
  if (short) return { hex: `#${short[1]}${short[1]}${short[2]}${short[2]}${short[3]}${short[3]}`.toLowerCase(), alpha: 1 };
  const rgba = /^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+)\s*)?\)$/i.exec(text);
  if (rgba) {
    const channel = (n: string) => Math.min(255, Number(n)).toString(16).padStart(2, "0");
    const alpha = rgba[4] === undefined ? 1 : Math.min(1, Math.max(0, Number(rgba[4])));
    return { hex: `#${channel(rgba[1])}${channel(rgba[2])}${channel(rgba[3])}`, alpha };
  }
  return { hex: "#ffffff", alpha: 1 };
}

/** 六位色加透明度拼回去：不透明写成六位色，半透明写成 rgba()，启动画面两种都认。 */
function joinColor(hex: string, alpha: number): string {
  const a = Math.round(alpha * 100) / 100;
  if (a >= 1) return hex;
  const n = (i: number) => parseInt(hex.slice(i, i + 2), 16);
  return `rgba(${n(1)},${n(3)},${n(5)},${a})`;
}

function ColorField({
  label,
  value,
  disabled,
  onChange,
}: {
  label: string;
  value: string;
  disabled: boolean;
  onChange: (next: string) => void;
}) {
  const { hex, alpha } = splitColor(value);
  return (
    <div className={"flex items-center justify-between gap-3 " + (disabled ? "opacity-40" : "")}>
      <span className="text-body text-foreground">{label}</span>
      <span className="flex items-center gap-2">
        <input
          type="range"
          min={0}
          max={100}
          value={Math.round(alpha * 100)}
          disabled={disabled}
          aria-label={`${label}不透明度`}
          title={`不透明度 ${Math.round(alpha * 100)}%`}
          className="w-24"
          onChange={(e) => onChange(joinColor(hex, Number(e.target.value) / 100))}
        />
        <span className="w-10 text-right text-meta tabular-nums text-muted-foreground">{Math.round(alpha * 100)}%</span>
        <input
          type="color"
          aria-label={label}
          disabled={disabled}
          className="h-8 w-16 cursor-pointer rounded border border-border bg-transparent disabled:cursor-not-allowed"
          value={hex}
          onChange={(e) => onChange(joinColor(e.target.value, alpha))}
        />
      </span>
    </div>
  );
}

export function ThemeSettings() {
  const [theme, setTheme] = useState<ThemeState>({});
  const [style, setStyle] = useState<SplashStyle>(STYLE_DEFAULTS);
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  const inputs = useRef<Record<string, HTMLInputElement | null>>({});
  // 封面亮度（bright）随换封面变：上传、恢复封面后再读一次，预览的自动配色跟着变。
  const loadStyle = (applyFade = false) =>
    fetch("/api/local/splash-style")
      .then((r) => r.json())
      .then((s) => {
        setStyle((old) => (applyFade ? { ...old, ...s } : { ...old, bright: s.bright ?? null }));
        if (applyFade && s.stand_fade) document.documentElement.style.setProperty("--eid-stand-fade", s.stand_fade);
      })
      .catch(() => {});

  useEffect(() => {
    void loadStyle(true);
  }, []);


  const load = () =>
    fetch("/api/local/theme")
      .then((r) => r.json())
      .then((data) => setTheme(data.slots ?? {}))
      .catch(() => {});

  useEffect(() => {
    void load();
  }, []);


  const saveStyle = async (value: SplashStyle = style, done = "已保存（立绘淡入立即生效，标题配色重启后生效）。") => {
    setBusy("style");
    setNotice("");
    try {
      // bright 是后端按封面算的，不由这里写。
      const body: Record<string, unknown> = { ...value };
      delete body.bright;
      const res = await fetch("/api/local/splash-style", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) throw new Error(`保存失败（${res.status}）`);
      document.documentElement.style.setProperty("--eid-stand-fade", value.stand_fade);
      setNotice(done);
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "保存失败");
    } finally {
      setBusy(null);
    }
  };
  const resetStyle = async () => {
    const defaults = { ...STYLE_DEFAULTS, bright: style.bright };
    setStyle(defaults);
    await saveStyle(defaults, "已恢复默认配色（标题配色重启后生效）。");
  };

  const upload = async (slot: string, file: File) => {
    setBusy(slot);
    setNotice("");
    try {
      const res = await fetch(`/api/local/theme?slot=${slot}&name=${encodeURIComponent(file.name)}`, {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream" },
        body: file,
      });
      if (!res.ok) {
        const detail = await res.text();
        throw new Error(detail.slice(0, 80));
      }
      await load();
      if (slot === "splash") void loadStyle();
      setNotice("已上传，几秒内生效。");
    } catch (e) {
      setNotice("上传失败：" + (e instanceof Error ? e.message : "未知错误"));
    } finally {
      setBusy(null);
    }
  };

  const reset = async (slot: string) => {
    setBusy(slot);
    try {
      await fetch(`/api/local/theme/slot?slot=${slot}`, { method: "DELETE" });
      await load();
      if (slot === "splash") void loadStyle();
      setNotice("已恢复默认。");
    } finally {
      setBusy(null);
    }
  };

  const resetAll = async () => {
    setBusy("all");
    try {
      await fetch("/api/local/theme", { method: "DELETE" });
      await load();
      void loadStyle();
      setNotice("已全部恢复默认。");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2 className="text-subtitle text-foreground">自定义主题</h2>
        <p className="text-meta text-muted-foreground">
          背景都可以放图片或 mp4 / webm 视频（视频静音循环播放），单个文件不超过 200 MB；文件只存在本机。
          背景按区域铺满：比例和建议不同时从中间裁掉多出的边，不会拉伸变形。建议尺寸按默认窗口（1280×800）估算，窗口越大越需要清晰的图。
        </p>
      </div>

      {notice && <p className="text-meta text-muted-foreground">{notice}</p>}

      <div className="flex flex-col gap-3">
        {SLOTS.map((slot) => {
          const current = theme[slot.key];
          return (
            <div key={slot.key} className="flex flex-col gap-2 rounded-xl border border-border p-4">
              <div className="flex items-baseline justify-between gap-3">
                <span className="text-body text-foreground">{slot.title}</span>
                <span className="text-meta text-muted-foreground">{current ? "已自定义" : "默认"}</span>
              </div>
              <p className="text-meta text-muted-foreground">
                {slot.hint}
                <br />
                格式：{slot.formats}　建议：{slot.ratio}
              </p>
              {current && current.video && (
                <video
                  src={`${current.url}${current.url.includes("?") ? "&" : "?"}v=${current.version}`}
                  muted
                  loop
                  autoPlay
                  playsInline
                  aria-label={slot.title}
                  className="max-h-40 w-auto self-start rounded-lg border border-border object-contain"
                />
              )}
              {current && !current.video && (
                <img
                  src={`${current.url}${current.url.includes("?") ? "&" : "?"}v=${current.version}`}
                  alt={slot.title}
                  className="max-h-40 w-auto rounded-lg border border-border object-contain"
                />
              )}
              <div className="flex items-center gap-2">
                <input
                  ref={(node) => {
                    inputs.current[slot.key] = node;
                  }}
                  type="file"
                  accept={slot.accept}
                  className="hidden"
                  onChange={(event) => {
                    const file = event.target.files?.[0];
                    if (file) void upload(slot.key, file);
                    event.target.value = "";
                  }}
                />
                <Button
                  size="sm"
                  disabled={busy !== null}
                  onClick={() => inputs.current[slot.key]?.click()}
                >
                  {busy === slot.key ? "上传中……" : "选择文件"}
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busy !== null || !current}
                  onClick={() => void reset(slot.key)}
                >
                  恢复默认
                </Button>
              </div>
            </div>
          );
        })}
      </div>

      <section className="flex flex-col gap-3 rounded-xl border border-border p-4">
        <div className="flex flex-col gap-1">
          <h2 className="text-subtitle text-foreground">启动画面标题配色</h2>
          <p className="text-meta text-muted-foreground">
            勾上「自动配色」时按封面亮度自动选：封面偏亮用深色文字，否则用默认的粉色；不勾时用下面自己调的颜色和不透明度。
          </p>
        </div>
        <SplashPreview
          title={style.title}
          glow={style.glow}
          shadow={style.shadow}
          subtitle={style.subtitle}
          auto={style.auto}
          bright={style.bright}
          cover={theme.splash ? { url: `${theme.splash.url}${theme.splash.url.includes("?") ? "&" : "?"}v=${theme.splash.version}`, video: theme.splash.video } : null}
        />
        <label className="flex items-center gap-2 text-body text-foreground">
          <input
            type="checkbox"
            checked={style.auto}
            onChange={(e) => setStyle({ ...style, auto: e.target.checked })}
          />
          自动配色
        </label>
        {[
          { key: "title", label: "标题颜色" },
          { key: "glow", label: "光晕颜色" },
          { key: "shadow", label: "投影颜色" },
          { key: "subtitle", label: "副标题颜色" },
        ].map((item) => (
          <ColorField
            key={item.key}
            label={item.label}
            value={style[item.key as keyof typeof LIGHT_TEXT]}
            disabled={style.auto}
            onChange={(next) => setStyle((old) => ({ ...old, [item.key]: next }))}
          />
        ))}
        {style.auto && <p className="text-meta text-muted-foreground">自动配色开着，上面的颜色暂不生效。</p>}
        <Button size="sm" className="self-start" disabled={busy !== null} onClick={() => void saveStyle()}>
          保存配色
        </Button>
        <Button size="sm" variant="outline" className="self-start" disabled={busy !== null} onClick={() => void resetStyle()}>
          恢复默认
        </Button>
      </section>
      <Button size="sm" variant="outline" className="self-start" disabled={busy !== null} onClick={() => void resetAll()}>
        全部恢复默认
      </Button>
    </div>
  );
}
