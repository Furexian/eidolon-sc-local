"use client";

import { useEffect, useRef, useState } from "react";

import { SectionHeading } from "@/components/app/SubpageHeader";
import { Button } from "@/components/ui/button";

type Info = { exists: boolean; size?: number; mtime?: string };

/** 数据备份：把数据库整个导出，或者把导入的备份换回去。 */
export function DataBackup() {
  const [info, setInfo] = useState<Info | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const fileInput = useRef<HTMLInputElement | null>(null);

  const load = () => {
    fetch("/api/local/backup/info")
      .then((r) => r.json())
      .then((data) => setInfo(data as Info))
      .catch(() => {});
  };

  useEffect(load, []);

  const exportBackup = () => {
    setNotice("正在导出…");
    window.location.href = "/api/local/backup";
    setTimeout(() => {
      setNotice("已开始下载，文件在浏览器的下载目录里。");
      load();
    }, 1200);
  };

  const importBackup = async (file: File) => {
    setBusy(true);
    setNotice("正在导入…");
    try {
      const buffer = await file.arrayBuffer();
      const res = await fetch("/api/local/restore", {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream" },
        body: buffer,
      });
      if (!res.ok) {
        setNotice(`导入失败：${(await res.text()).slice(0, 120)}`);
        return;
      }
      setNotice("导入成功。请关闭软件再重新打开，数据才会生效。");
      load();
    } catch (e) {
      setNotice(`导入失败：${String(e).slice(0, 120)}`);
    } finally {
      setBusy(false);
    }
  };

  const sizeText = info?.exists && info.size
    ? `${(info.size / 1024 / 1024).toFixed(1)} MB · 最后修改 ${info.mtime}`
    : "还没有数据库";

  return (
    <section className="flex flex-col gap-3">
      <SectionHeading>数据备份</SectionHeading>
      <p className="text-meta text-muted-foreground">
        聊天记录、记忆、好感度、礼物都在同一个数据库里。导出后可以随时导回来。
      </p>
      <p className="text-meta text-muted-foreground">当前：{sizeText}</p>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" onClick={exportBackup} disabled={busy}>
          导出备份
        </Button>
        <Button size="sm" variant="outline" onClick={() => fileInput.current?.click()} disabled={busy}>
          导入备份
        </Button>
        <input
          ref={fileInput}
          type="file"
          accept=".db,application/octet-stream"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) void importBackup(file);
            e.target.value = "";
          }}
        />
      </div>
      {notice && <p className="text-meta text-foreground">{notice}</p>}
    </section>
  );
}
