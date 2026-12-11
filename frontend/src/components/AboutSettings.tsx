import { DataBackup } from "@/components/DataBackup";
import { SponsorDialog } from "@/components/SponsorDialog";
import { SettingsRow } from "@/components/settings/SettingsRow";
import { copy } from "@/i18n";
import {
  LOCAL_BILIBILI_URL,
  REPOSITORY_URL,
  UPSTREAM_BILIBILI_URL,
  UPSTREAM_REPOSITORY_URL,
} from "@/lib/repository";

const t = copy.settings.about;

/**
 * 设置「关于」：本地版仓库、本地版 B 站、原作者仓库与 B 站、数据备份，
 * 下面是致谢、反馈说明、两段免责声明（版权、AI 生成），最后一行小字。
 * 外部链接在新标签页打开，通话照常。
 */
export function AboutSettings() {
  return (
    <div className="flex flex-col">
      <ul className="-mx-4">
        <li>
          <SettingsRow href={REPOSITORY_URL} label={t.repository} summary={t.repositorySummary} isExternal />
        </li>
        <li>
          <SettingsRow href={LOCAL_BILIBILI_URL} label={t.localBilibili} isExternal />
        </li>
        <li>
          <SettingsRow href={UPSTREAM_REPOSITORY_URL} label={t.upstreamRepository} isExternal />
        </li>
        <li>
          <SettingsRow href={UPSTREAM_BILIBILI_URL} label={t.upstreamBilibili} isExternal />
        </li>
      </ul>
      <div className="py-4">
        <DataBackup />
      </div>
      <div className="flex flex-col gap-5 py-4">
        <section className="flex flex-col gap-1.5">
          <h3 className="text-sm font-medium text-foreground">{t.thanksTitle}</h3>
          <p className="whitespace-pre-line text-meta leading-relaxed text-muted-foreground">
            {t.thanksBody}
          </p>
        </section>
        <section className="flex flex-col gap-1.5">
          <h3 className="text-sm font-medium text-foreground">{t.feedbackTitle}</h3>
          <p className="whitespace-pre-line text-meta leading-relaxed text-muted-foreground">
            {t.feedbackBody}
          </p>
        </section>
        {t.disclaimers.map((item) => (
          <section key={item.title} className="flex flex-col gap-1.5">
            <h3 className="text-sm font-medium text-foreground">{item.title}</h3>
            <p className="whitespace-pre-line text-meta leading-relaxed text-muted-foreground">
              {item.body}
            </p>
          </section>
        ))}
      </div>
      <p className="pb-2 text-meta text-muted-foreground">{t.disclaimer}</p>
      <div className="pb-4">
        <SponsorDialog />
      </div>
    </div>
  );
}