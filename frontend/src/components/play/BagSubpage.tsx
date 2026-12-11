"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { SectionHeading } from "@/components/app/SubpageHeader";
import { GiftTile } from "@/components/gifts/GiftTile";
import { PlayShell, PlaySubpageHeader } from "@/components/play/PlayShell";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { copy } from "@/i18n";
import { sortHeld, type GiftInfo } from "@/lib/gifts";

type Held = { gift_id: string; count: number };
type Status = { id: string; tier: string; cooling: boolean };
type GiftState = { backpack?: Held[]; reset_cards?: number; characters?: Status[] };
type Character = { id: string; name: string; avatar_url?: string; color?: string };

const t = copy.play.bag;
const tiers = copy.conversation.affinity.tiers;

/** 背包：重置卡、礼物，还有按人选的重置。 */
export function BagSubpage() {
  const [state, setState] = useState<GiftState | null>(null);
  const [catalog, setCatalog] = useState<GiftInfo[]>([]);
  const [characters, setCharacters] = useState<Character[]>([]);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [notice, setNotice] = useState("");

  const load = useCallback(() => {
    fetch("/api/gifts")
      .then((r) => r.json())
      .then((data) => setState(data as GiftState))
      .catch(() => {});
    fetch("/api/gifts/catalog")
      .then((r) => r.json())
      .then((data) => {
        const list = Array.isArray(data) ? data : (data?.gifts ?? []);
        setCatalog(list as GiftInfo[]);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    load();
    fetch("/api/characters")
      .then((r) => r.json())
      .then((data) => setCharacters(Array.isArray(data) ? data : []))
      .catch(() => {});
  }, [load]);

  const statusOf = useMemo(() => {
    const map = new Map<string, Status>();
    for (const item of state?.characters ?? []) map.set(item.id, item);
    return map;
  }, [state]);

  const items = sortHeld(
    (state?.backpack ?? []).flatMap((held) => {
      const gift = catalog.find((item) => item.id === held.gift_id);
      return held.count > 0 && gift ? [{ gift, count: held.count }] : [];
    }),
    catalog,
  );
  const total = items.reduce((n, held) => n + held.count, 0);
  const resetCards = state?.reset_cards ?? 0;

  const toggle = (id: string) => {
    setChosen((old) => {
      const next = new Set(old);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const pickBelowTrust = () => {
    const ids = characters
      .filter((c) => {
        const s = statusOf.get(c.id);
        return s && (s.tier === "cold" || s.tier === "distant");
      })
      .map((c) => c.id);
    setChosen(new Set(ids));
  };

  const pickAll = () => setChosen(new Set(characters.map((c) => c.id)));
  const clear = () => setChosen(new Set());

  const useCards = async () => {
    if (chosen.size === 0) return;
    if (chosen.size > resetCards) {
      setNotice(`重置卡不够：选了 ${chosen.size} 位，只有 ${resetCards} 张。`);
      return;
    }
    setBusy(true);
    setNotice("");
    try {
      const res = await fetch("/api/gifts/resets", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ character_ids: [...chosen] }),
      });
      if (!res.ok) {
        const text = await res.text();
        setNotice(`重置失败：${text.slice(0, 120)}`);
      } else {
        setNotice(`已重置 ${chosen.size} 位，好感回到「信任」。`);
        setChosen(new Set());
        load();
      }
    } catch (e) {
      setNotice(`重置失败：${String(e).slice(0, 120)}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <PlayShell header={<PlaySubpageHeader title={t.title} />}>
      <SectionHeading>{t.resetCards}</SectionHeading>
      <div className="flex items-center gap-4 rounded-xl border border-border bg-foreground/[0.03] px-4 py-4">
        <div className="shrink-0">
          <GiftTile isResetCard size="small" />
        </div>
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <div className="flex items-baseline gap-2">
            <span className="text-display text-foreground">{resetCards}</span>
            <span className="text-meta text-muted-foreground">张</span>
          </div>
          <p className="text-meta text-muted-foreground">{t.resetCardHint}</p>
        </div>
      </div>

      <div className="mt-3 flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="outline" onClick={pickBelowTrust}>
            选冷淡/疏远
          </Button>
          <Button size="sm" variant="outline" onClick={pickAll}>
            全选
          </Button>
          <Button size="sm" variant="outline" onClick={clear}>
            清空
          </Button>
          <span className="text-meta text-muted-foreground">
            已选 {chosen.size} 位 · 需要 {chosen.size} 张
          </span>
          <Button size="sm" disabled={busy || chosen.size === 0} onClick={() => setConfirming(true)}>
            {busy ? "重置中…" : "使用重置卡"}
          </Button>
        </div>
        {notice && <p className="text-meta text-foreground">{notice}</p>}
        <AlertDialog open={confirming} onOpenChange={setConfirming}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>确认重置 {chosen.size} 位偶像？</AlertDialogTitle>
              <AlertDialogDescription>
                会消耗 {chosen.size} 张重置卡，她们的 好感度回到「信任」，记忆保留。
                选中的人哪怕现在是「亲密」也会被拉回信任。
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>取消</AlertDialogCancel>
              <AlertDialogAction onClick={() => { setConfirming(false); void useCards(); }}>
                确认重置
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
          {characters.map((c) => {
            const s = statusOf.get(c.id);
            const picked = chosen.has(c.id);
            return (
              <button
                key={c.id}
                type="button"
                onClick={() => toggle(c.id)}
                className={
                  "flex items-center gap-2 rounded-xl border px-3 py-2 text-left transition-colors " +
                  (picked ? "border-primary bg-foreground/[0.08]" : "border-border bg-foreground/[0.02]")
                }
              >
                {c.avatar_url ? (
                  <img src={c.avatar_url} alt="" className="size-8 shrink-0 rounded-full object-cover" />
                ) : (
                  <span className="size-8 shrink-0 rounded-full bg-muted" />
                )}
                <span className="flex min-w-0 flex-col">
                  <span className="truncate text-body text-foreground">{c.name}</span>
                  <span className="text-meta text-muted-foreground">
                    {s ? (s.cooling ? "冷却中" : tiers[s.tier as keyof typeof tiers] ?? s.tier) : "—"}
                  </span>
                </span>
              </button>
            );
          })}
        </div>
      </div>

      <SectionHeading>{t.items}</SectionHeading>
      {state === null ? (
        <p className="text-body text-muted-foreground">{t.loading}</p>
      ) : items.length === 0 ? (
        <div className="rounded-xl border border-dashed border-border px-4 py-8 text-center">
          <p className="text-body text-muted-foreground">{t.empty}</p>
        </div>
      ) : (
        <>
          <p className="text-meta text-muted-foreground">{t.total(total)}</p>
          <div className="grid grid-cols-3 gap-3 sm:grid-cols-4 lg:grid-cols-5">
            {items.map((held) => (
              <div key={held.gift.id} className="flex flex-col gap-1">
                <div className="relative">
                  <GiftTile gift={held.gift} size="fill" />
                  <span className="absolute right-1 bottom-1 rounded bg-background/80 px-1 text-meta text-foreground">
                    ×{held.count}
                  </span>
                </div>
                <span className="truncate text-meta text-muted-foreground">{held.gift.name}</span>
              </div>
            ))}
          </div>
        </>
      )}
    </PlayShell>
  );
}
