import type { ReactNode } from "react";

import { AboutSettings } from "@/components/AboutSettings";
import { ApiSettings } from "@/components/ApiSettings";
import { AppearanceSettings } from "@/components/AppearanceSettings";
import { CallSettings } from "@/components/CallSettings";
import { CyclesSettings } from "@/components/CyclesSettings";
import { MemoriesSettings } from "@/components/MemoriesSettings";
import { ProducerProfileSettings } from "@/components/ProducerProfileSettings";
import { ReachOutsSettings } from "@/components/ReachOutsSettings";
import { SettingsPane } from "@/components/settings/SettingsPane";
import { StatsSettings } from "@/components/StatsSettings";
import type { SettingsCategory } from "@/lib/settingsCategory";

/** 各类二级页面的内容，按 spec「设置：二级」。记忆和统计自己带页首末端的「清空」「分享」，整页由它们画。 */
const PANELS: Record<Exclude<SettingsCategory, "memories" | "stats">, ReactNode> = {
  profile: <ProducerProfileSettings />,
  call: <CallSettings />,
  "reach-outs": <ReachOutsSettings />,
  cycles: <CyclesSettings />,
  appearance: <AppearanceSettings />,
  api: <ApiSettings />,
  about: <AboutSettings />,
};

/** 设置一类的二级页面。 */
export function SettingsCategoryPage({ category }: { category: SettingsCategory }) {
  if (category === "memories") return <MemoriesSettings />;
  if (category === "stats") return <StatsSettings />;
  return <SettingsPane category={category}>{PANELS[category]}</SettingsPane>;
}
