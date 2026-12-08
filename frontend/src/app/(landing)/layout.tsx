import "../globals.css";

/** 本地版没有落地页：根路径直接跳去对话列表（见 page.tsx）。 */
export default function LandingLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}