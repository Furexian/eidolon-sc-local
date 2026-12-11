"use client";

import { useEffect, useRef, useState } from "react";

/**
 * 启动画面标题配色的预览：照桌面端 splash.html 的 1280×800 版面搭，再整体缩小。
 * 头像位是灰色圆环占位，中间的字和配色与真实启动画面一致，改颜色时实时跟着变。
 */

const STAGE_WIDTH = 1280;
const STAGE_HEIGHT = 800;

/** 自动配色的两套，和 desktop/main.js 的 LIGHT_TEXT / DARK_TEXT 一致：封面亮度超过 0.55 用深色字。 */
export const LIGHT_TEXT = {
  title: "#ffbad6",
  glow: "rgba(255,186,214,0.35)",
  shadow: "rgba(0,0,0,0.8)",
  subtitle: "rgba(255,255,255,0.5)",
};
const DARK_TEXT = {
  title: "#1b1b22",
  glow: "rgba(255,255,255,0.55)",
  shadow: "rgba(0,0,0,0.35)",
  subtitle: "rgba(24,24,32,0.75)",
};
const BRIGHT_COVER = 0.55;

export type SplashCover = { url: string; video: boolean };

const SPLASH_CSS = `
.eid-splash-wing { position: absolute; top: 0; bottom: 0; width: 640px; overflow: hidden; }
.eid-splash-wing-left {
  left: 0;
  -webkit-mask-image: linear-gradient(to right, #000 0%, #000 52%, rgba(0,0,0,0.82) 66%, rgba(0,0,0,0.5) 78%, rgba(0,0,0,0.22) 88%, rgba(0,0,0,0.06) 95%, rgba(0,0,0,0) 100%);
  mask-image: linear-gradient(to right, #000 0%, #000 52%, rgba(0,0,0,0.82) 66%, rgba(0,0,0,0.5) 78%, rgba(0,0,0,0.22) 88%, rgba(0,0,0,0.06) 95%, rgba(0,0,0,0) 100%);
}
.eid-splash-wing-right {
  right: 0;
  -webkit-mask-image: linear-gradient(to left, #000 0%, #000 52%, rgba(0,0,0,0.82) 66%, rgba(0,0,0,0.5) 78%, rgba(0,0,0,0.22) 88%, rgba(0,0,0,0.06) 95%, rgba(0,0,0,0) 100%);
  mask-image: linear-gradient(to left, #000 0%, #000 52%, rgba(0,0,0,0.82) 66%, rgba(0,0,0,0.5) 78%, rgba(0,0,0,0.22) 88%, rgba(0,0,0,0.06) 95%, rgba(0,0,0,0) 100%);
}
.eid-splash-stack { position: absolute; inset: 0; display: flex; flex-direction: column; justify-content: space-evenly; padding: 24px 0; }
.eid-splash-row { display: flex; gap: 22px; width: max-content; animation: eid-splash-drift 3600s linear infinite; }
.eid-splash-row-reverse { animation-direction: reverse; }
@keyframes eid-splash-drift { from { transform: translateX(0); } to { transform: translateX(-50%); } }
.eid-splash-face {
  flex: 0 0 auto; width: 104px; height: 104px; border-radius: 50%;
  background: linear-gradient(150deg, #33323d, #211f28);
  border: 1px solid rgba(255,186,214,0.18);
  box-shadow: 0 8px 26px rgba(0,0,0,0.55);
}
.eid-splash-face:nth-child(3n) { background: linear-gradient(150deg, #3b3947, #26242f); }
.eid-splash-fade { position: absolute; left: 0; right: 0; bottom: 0; height: 144px; background: linear-gradient(180deg, rgba(11,11,15,0) 0%, rgba(11,11,15,0.92) 100%); }
.eid-splash-center { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; padding: 0 60px; }
.eid-splash-kicker { font-size: 11px; letter-spacing: 0.55em; text-transform: uppercase; color: rgba(255,255,255,0.45); margin-bottom: 11px; }
.eid-splash-title { font-family: "Times New Roman", "Songti SC", serif; font-weight: 700; font-size: 53px; letter-spacing: 0.02em; }
.eid-splash-subtitle { margin-top: 11px; font-size: 13px; letter-spacing: 0.24em; }
.eid-splash-status-wrap { position: absolute; left: 0; right: 0; bottom: 40px; text-align: center; }
.eid-splash-status { font-size: 12px; letter-spacing: 0.12em; color: rgba(255,255,255,0.7); text-shadow: 0 1px 8px rgba(0,0,0,0.9); }
.eid-splash-bar { position: relative; margin: 10px auto 0; width: 190px; height: 2px; border-radius: 2px; background: rgba(255,255,255,0.14); overflow: hidden; }
.eid-splash-bar::after { content: ""; position: absolute; left: -40%; top: 0; width: 40%; height: 100%; background: #ffbad6; animation: eid-splash-slide 1.3s infinite ease-in-out; }
@keyframes eid-splash-slide { 0% { left: -40%; } 100% { left: 100%; } }
`;

function rings(count: number) {
  return Array.from({ length: count }, (_, index) => <span key={index} className="eid-splash-face" />);
}

export function SplashPreview({
  title,
  glow,
  shadow,
  subtitle,
  auto,
  bright,
  cover,
}: {
  title: string;
  glow: string;
  shadow: string;
  subtitle: string;
  auto: boolean;
  /** 封面的平均亮度（0–1），没换封面时没有。 */
  bright?: number | null;
  /** 换过的封面：真实启动画面铺满它、压一层 35% 的黑，图片封面还会藏起两侧头像。 */
  cover?: SplashCover | null;
}) {
  const wrap = useRef<HTMLDivElement | null>(null);
  const [scale, setScale] = useState(0);

  useEffect(() => {
    const element = wrap.current;
    if (!element) return;
    const fit = () => setScale(element.clientWidth / STAGE_WIDTH);
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const look = auto
    ? (typeof bright === "number" && bright > BRIGHT_COVER ? DARK_TEXT : LIGHT_TEXT)
    : { title, glow, shadow, subtitle };
  const imageCover = cover && !cover.video ? cover : null;

  return (
    <div
      ref={wrap}
      className="relative w-full overflow-hidden rounded-xl bg-[#0b0b0f]"
      style={{ height: scale ? STAGE_HEIGHT * scale : 280 }}
    >
      <style dangerouslySetInnerHTML={{ __html: SPLASH_CSS }} />
      <div
        className="absolute left-0 top-0 overflow-hidden"
        style={{ width: STAGE_WIDTH, height: STAGE_HEIGHT, transform: `scale(${scale || 1})`, transformOrigin: "top left", background: "#0b0b0f" }}
      >
        {cover?.video && (
          <video src={cover.url} muted loop autoPlay playsInline className="absolute inset-0 size-full" style={{ objectFit: "fill" }} />
        )}
        {imageCover && (
          <div className="absolute inset-0" style={{ backgroundImage: `url("${imageCover.url}")`, backgroundSize: "100% 100%" }} />
        )}
        {cover && <div className="absolute inset-0" style={{ background: "rgba(0,0,0,0.35)" }} />}
        {!imageCover && (<>
        <div className="eid-splash-wing eid-splash-wing-left">
          <div className="eid-splash-stack">
            <div className="eid-splash-row">{rings(16)}</div>
            <div className="eid-splash-row eid-splash-row-reverse">{rings(16)}</div>
            <div className="eid-splash-row">{rings(16)}</div>
          </div>
        </div>
        <div className="eid-splash-wing eid-splash-wing-right">
          <div className="eid-splash-stack">
            <div className="eid-splash-row eid-splash-row-reverse">{rings(16)}</div>
            <div className="eid-splash-row">{rings(16)}</div>
            <div className="eid-splash-row eid-splash-row-reverse">{rings(16)}</div>
          </div>
        </div>
        </>)}

        <div className="eid-splash-fade" />

        <div className="eid-splash-center">
          <div className="eid-splash-kicker">283 Production</div>
          <div className="eid-splash-title" style={{ color: look.title, textShadow: `0 0 60px ${look.glow}, 0 2px 18px ${look.shadow}` }}>
            Eidolon-SC
          </div>
          <div className="eid-splash-subtitle" style={{ color: look.subtitle }}>
            偶像大师 闪耀色彩
          </div>
        </div>

        <div className="eid-splash-status-wrap">
          <div className="eid-splash-status">正在准备……</div>
          <div className="eid-splash-bar" />
        </div>
      </div>
    </div>
  );
}
