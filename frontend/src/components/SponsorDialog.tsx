"use client";

import { useState } from "react";

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { copy } from "@/i18n";

const t = copy.settings.about;

/**
 * 关于页最下面的「赞助作者？」：点了弹出一张赞赏码。
 * 图片放在 public/sponsor-qr.png，换码时替换同名文件即可，不用改代码。
 */
export function SponsorDialog() {
  const [open, setOpen] = useState(false);

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger
        render={
          <button
            type="button"
            className="cursor-pointer self-start text-left text-sm font-medium text-foreground hover:underline"
          />
        }
      >
        {t.sponsorButton}
      </DialogTrigger>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle>{t.sponsorTitle}</DialogTitle>
          <DialogDescription>{t.sponsorHint}</DialogDescription>
        </DialogHeader>
        <div className="mx-auto w-full max-w-[260px]">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src="/sponsor-qr.png"
            alt={t.sponsorAlt}
            width={260}
            height={260}
            className="w-full rounded-xl bg-white"
          />
        </div>
      </DialogContent>
    </Dialog>
  );
}
