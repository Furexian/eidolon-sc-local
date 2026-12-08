"use client";

import { useEffect, useRef, useState } from "react";

import { apiHeaders, type Character, type Outfit } from "@/lib/api";
import {
  loadOutfitChoice,
  outfitsToTry,
  prefetchedFiles,
  readOutfitList,
  saveOutfitChoice,
  shouldPrefetch,
  wornOutfit,
  type OutfitCard,
} from "@/lib/standOutfit";

import { SPINE_RUNTIME_URL } from "./stand/spineRuntime";

type WearState = { managed: boolean; id: string | null; revision: number; initial: boolean; has_reference: boolean; asset_key?: string };
type RemoteWear = { endpoint: string; state: WearState };

function updateWear(last: RemoteWear | null, endpoint: string, state: WearState): RemoteWear {
  if (last?.endpoint === endpoint) {
    const old = last.state;
    if (old.revision > state.revision) return last;
    if (old.revision === state.revision && old.id === state.id && old.asset_key === state.asset_key) {
      // An earlier poll can finish after this revision's reference upload.
      if (old.has_reference && !state.has_reference) state = { ...state, has_reference: true };
      if (old.has_reference === state.has_reference && old.initial === state.initial && old.managed === state.managed) {
        return last;
      }
    }
  }
  return { endpoint, state };
}

export type StandOutfits = {
  /** 她的卡片，按衣装清单的顺序；清单还在读时为 null。 */
  cards: OutfitCard[] | null;
  /** 衣装清单这次没读到（`cards` 为空）。 */
  isListFailed: boolean;
  /** 她穿的那套：选中的，没选过或者清单里没有了是默认衣装。 */
  worn: Outfit;
  /** 通话时立绘依次试的衣装：她穿的那套，再是默认衣装。 */
  toTry: Outfit[];
  /** 换上这一套（记在这台设备上）。 */
  wear: (outfitId: string) => Promise<void>;
  /** 清单没读到时再读一次。 */
  reloadList: () => void;
};

/**
 * 她的衣装（spec「衣装与换衣装」）：读她的衣装清单，读写这台设备上为她选的那套，定下她穿哪套
 * （清单还没到或者读不到时，按存储桶的布局找选中的那套，见 `wornOutfit`）。
 * 读到选择之后，趁浏览器空闲把 runtime 和她穿的那套预取进缓存；开了省流量就不预取，
 * 等按下打电话键再下载。她没有立绘时返回 null。
 */
export function useStandOutfits(character: Character): StandOutfits | null {
  const { id: characterId, stand } = character;
  const listUrl = stand?.outfits_url ?? null;
  const [choice, setChoice] = useState<{ characterId: string; outfitId: string | null } | null>(null);
  const [list, setList] = useState<{ url: string; cards: OutfitCard[] | null; attempt: number } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const endpoint = "/api/characters/" + encodeURIComponent(characterId) + "/wardrobe";
  const [remote, setRemote] = useState<RemoteWear | null>(null);
  const renderedUrl = useRef<string | null>(null);
  const state = remote?.endpoint === endpoint ? remote.state : null;

  useEffect(() => {
    if (!listUrl) return;
    const abort = new AbortController();
    const { signal } = abort;
    let timer: number;
    let revision: number | undefined;
    let checkedLegacy = false;
    async function poll() {
      let delay = 0;
      try {
        const query = revision === undefined ? "" : "?after=" + revision;
        const response = await fetch(endpoint + query, { signal, headers: apiHeaders(), cache: "no-store" });
        if (!response.ok) throw new Error("无法读取衣装");
        let next: WearState = await response.json();
        if (next.managed && next.initial && !checkedLegacy) {
          const saved = loadOutfitChoice(characterId);
          if (saved && saved !== next.id) {
            const result = await putChoice(endpoint, saved, next.revision, true, signal);
            if (result.ok) next = await result.json();
          }
        }
        checkedLegacy = true;
        if (signal.aborted) return;
        const updated = next;
        setRemote((last) => updateWear(last, endpoint, updated));
        if (!next.managed) return;
        revision = next.revision;
      } catch {
        delay = 2000;
      }
      if (!signal.aborted) timer = window.setTimeout(poll, delay);
    }
    void poll();
    return () => { abort.abort(); window.clearTimeout(timer); };
  }, [characterId, listUrl, endpoint]);

  // 本机存的选择只在浏览器里读得到，挂载后再读。
  useEffect(() => {
    setChoice({ characterId, outfitId: loadOutfitChoice(characterId) });
  }, [characterId]);

  useEffect(() => {
    if (!listUrl) return;
    const url = absolute(listUrl);
    let current = true;
    fetch(url)
      .then((response) => {
        if (!response.ok) throw new Error(`衣装清单 ${response.status}`);
        return response.json();
      })
      .then(
        (json: unknown) => current && setList({ url: listUrl, cards: readOutfitList(json, url), attempt }),
        () => current && setList({ url: listUrl, cards: null, attempt }),
      );
    return () => {
      current = false;
    };
  }, [listUrl, attempt]);

  const outfitId = state?.managed ? state.id : choice?.characterId === characterId ? choice.outfitId : null;
  const settled = list?.url === listUrl && list.attempt === attempt ? list : null;
  const cards = settled?.cards ?? null;
  const selected = stand && listUrl ? wornOutfit(outfitId, cards, stand.default_outfit, absolute(listUrl)) : null;
  const worn = selected && state?.id === selected.id && state.asset_key ? versionedStand(selected, state.asset_key) : selected;
  const referenceUrl = state?.managed && !state.has_reference && state.id === worn?.id ? worn?.url : null;
  const revision = state?.revision;
  useEffect(() => {
    if (!referenceUrl || !outfitId || revision === undefined) return;
    const outfit = { id: outfitId, url: referenceUrl };
    let active = true;
    let timer: number;
    const send = async () => {
      try {
        const { sendOutfitReference } = await import("./stand/outfitReference");
        if (!active) return;
        const saved = await sendOutfitReference(endpoint, outfit, revision);
        if (active && saved) {
          renderedUrl.current = outfit.url;
          setRemote((last) => last?.endpoint === endpoint && last.state.revision === revision
            ? { endpoint, state: { ...last.state, has_reference: true } } : last);
        }
      } catch {
        if (active) timer = window.setTimeout(send, 5000);
      }
    };
    void send();
    return () => { active = false; window.clearTimeout(timer); };
  }, [endpoint, referenceUrl, outfitId, revision]);

  // 托管衣装要等到版本确定才预取，以免把同一套素材再按无版本的地址下载一次。
  const prefetchUrl = state && choice?.characterId === characterId && worn && !referenceUrl ? worn.url : null;
  useEffect(() => {
    if (!prefetchUrl || renderedUrl.current === prefetchUrl || !shouldPrefetch(connection())) return;
    const files = prefetchedFiles({ url: prefetchUrl }, SPINE_RUNTIME_URL);
    return whenIdle(() => {
      // 读完响应体才算进了缓存；预取失败无所谓，打电话时再下载。
      for (const file of files) fetch(file).then((response) => response.arrayBuffer()).catch(() => {});
    });
  }, [prefetchUrl]);

  if (!stand || !worn) return null;
  return {
    cards: settled ? (settled.cards ?? []) : null,
    isListFailed: settled !== null && settled.cards === null,
    worn,
    toTry: state?.managed ? (state.id ? [worn] : []) : outfitsToTry(worn, stand.default_outfit),
    wear: async (id) => {
      if (!state) throw new Error("衣装尚未载入，请稍后再试");
      if (state.managed) {
        const result = await putChoice(endpoint, id, state.revision);
        if (!result.ok) throw new Error(result.status === 409 ? "她刚刚换装，请重新选择" : "无法换上这套立绘，请检查素材后重试");
        const updated: WearState = await result.json();
        setRemote((last) => updateWear(last, endpoint, updated));
      }
      saveOutfitChoice(characterId, id);
      setChoice({ characterId, outfitId: id });
    },
    reloadList: () => setAttempt((n) => n + 1),
  };
}

function putChoice(endpoint: string, id: string, revision: number, importing = false, signal?: AbortSignal) {
  return fetch(endpoint, {
    method: "PUT", headers: apiHeaders({ "content-type": "application/json" }), signal,
    body: JSON.stringify({ outfit_id: id, revision, importing }),
  });
}

/** 清单的绝对地址：后端给的一般已经是绝对地址，相对的按当前页面算。 */
function absolute(url: string): string {
  return new URL(url, typeof window === "undefined" ? undefined : window.location.href).href;
}

/** The portable asset server can serve the exact installed revision under an immutable URL. */
function versionedStand(outfit: Outfit, key: string): Outfit {
  const url = new URL(outfit.url);
  if (url.port !== "8765" || !["127.0.0.1", "localhost", "[::1]"].includes(url.hostname)
      || !url.pathname.startsWith("/spine/") || !/^[0-9a-f]{64}$/.test(key)) return outfit;
  url.pathname = "/v/" + key + url.pathname;
  return { ...outfit, url: url.href };
}

/** 浏览器的网络信息（`navigator.connection`），不是所有浏览器都有。 */
function connection(): { saveData?: boolean } | undefined {
  return (navigator as Navigator & { connection?: { saveData?: boolean } }).connection;
}

/** 浏览器空闲时执行；Safari 没有 requestIdleCallback，稍后执行。返回取消的函数。 */
function whenIdle(run: () => void): () => void {
  if (typeof window.requestIdleCallback === "function") {
    const handle = window.requestIdleCallback(run, { timeout: IDLE_TIMEOUT_MS });
    return () => window.cancelIdleCallback(handle);
  }
  const handle = window.setTimeout(run, IDLE_FALLBACK_MS);
  return () => window.clearTimeout(handle);
}

/** 一直不空闲时，最迟这么久之后也预取（毫秒）。 */
const IDLE_TIMEOUT_MS = 5000;
/** 没有 requestIdleCallback 时，打开对话页这么久之后预取（毫秒）。 */
const IDLE_FALLBACK_MS = 2000;
