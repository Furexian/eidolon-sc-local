"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { useDirectory } from "@/components/conversations/ConversationDirectory";
import { herVars } from "@/theme/herVars";

/**
 * 她主动打来：轮询后端待接的来电，弹一层「她打来了」，接听就进她的对话页并自动拨号。
 * 拒接、三十秒没接都回填给后端（约定来电没接算毁约，自动来电只记一笔）。
 */

type Invite = { character_id: string; kind: string; at: string; appointment_id: number | null };

const POLL_MS = 5000;
const RING_MS = 30000;

export function IncomingCall() {
  const router = useRouter();
  const { characters, call, held, isHeldShown } = useDirectory();
  const [invite, setInvite] = useState<Invite | null>(null);
  const [busy, setBusy] = useState(false);
  const inviteRef = useRef<Invite | null>(null);
  const timer = useRef<number | null>(null);

  const clearTimer = () => {
    if (timer.current !== null) {
      window.clearTimeout(timer.current);
      timer.current = null;
    }
  };

  const dismiss = (result: "declined" | "missed") => {
    const current = inviteRef.current;
    clearTimer();
    inviteRef.current = null;
    setInvite(null);
    if (!current) return;
    void fetch(`/api/local/calls/${encodeURIComponent(current.character_id)}/result`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ result }),
    }).catch(() => {});
  };

  const show = (next: Invite) => {
    if (inviteRef.current) {
      // 已经有一通在响：后来的先记成没接，别叠两层。
      void fetch(`/api/local/calls/${encodeURIComponent(next.character_id)}/result`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ result: "missed" }),
      }).catch(() => {});
      return;
    }
    inviteRef.current = next;
    // 每一通新来电都从「还没点接听」开始：这个弹窗一直挂在导航外壳里不会重建，
    // 上一通接听时设的 busy 不清掉，之后的来电点「接听」就没有反应了。
    setBusy(false);
    setInvite(next);
    clearTimer();
    timer.current = window.setTimeout(() => dismiss("missed"), RING_MS);
  };

  useEffect(() => {
    let stopped = false;
    const poll = async () => {
      if (stopped || inviteRef.current) return;
      try {
        const res = await fetch("/api/local/calls/pending", { cache: "no-store" });
        if (!res.ok) return;
        const data = (await res.json()) as { invites?: Invite[] };
        const next = data.invites?.[0];
        if (!next || stopped) return;
        if (call !== null) {
          // 正在通话：这通算忙线，记一笔旁白，不叠一层来电。
          await fetch(`/api/local/calls/${encodeURIComponent(next.character_id)}/result`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ result: "busy" }),
          }).catch(() => {});
          return;
        }
        show(next);
      } catch {
        // 后端重启中，下一轮再试
      }
    };
    void poll();
    const id = window.setInterval(() => void poll(), POLL_MS);
    return () => {
      stopped = true;
      window.clearInterval(id);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [call]);

  useEffect(() => () => clearTimer(), []);

  if (!invite) return null;
  const character = characters?.find((c) => c.id === invite.character_id);
  if (!character) return null;

  const accept = () => {
    if (busy) return;
    setBusy(true);
    clearTimer();
    inviteRef.current = null;
    setInvite(null);
    // 她的对话页正开着：直接在这一页拨号。以前是带着 incoming=1 再 push 同一个地址，
    // 同一页不会重新挂载，自动拨号那段不触发，所以点了接通也进不去电话界面。
    const live = held && held.characterId === character.id && isHeldShown ? held : null;
    if (live && live.snapshot().canDial) {
      void live.startCall();
    } else {
      router.push(`/conversation/${encodeURIComponent(character.id)}?incoming=1`);
    }
    // 回填放在拨号后面：接电话这一下要留给拨号本身，别被网络请求拖过去。
    void fetch(`/api/local/calls/${encodeURIComponent(character.id)}/result`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ result: "answered" }),
    }).catch(() => {
      // 回填失败也照样接
    });
  };

  return (
    <div
      style={herVars(character.color)}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-label={`${character.name} 打来了`}
    >
      <div className="flex w-80 flex-col items-center gap-5 rounded-2xl border border-border bg-card p-6 shadow-2xl">
        <div className="flex size-24 items-center justify-center overflow-hidden rounded-full border-2 border-border bg-muted">
          {character.avatar_url ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={character.avatar_url} alt="" className="size-full object-cover" />
          ) : (
            <span className="text-title text-foreground">{character.name.slice(0, 1)}</span>
          )}
        </div>
        <div className="flex flex-col items-center gap-1 text-center">
          <p className="text-body text-muted-foreground">她打来了</p>
          <p className="text-title text-foreground">{character.name}</p>
          <p className="text-meta text-muted-foreground">
            {invite.kind === "appointment" ? "约好的时间到了" : "想和你说说话"}
          </p>
        </div>
        <div className="flex w-full gap-3">
          <button
            type="button"
            onClick={() => dismiss("declined")}
            className="flex-1 rounded-lg border border-border bg-background px-3 py-2 text-body text-foreground"
          >
            拒接
          </button>
          <button
            type="button"
            onClick={() => void accept()}
            className="flex-1 rounded-lg bg-primary px-3 py-2 text-body font-medium text-primary-foreground"
          >
            接听
          </button>
        </div>
      </div>
    </div>
  );
}
