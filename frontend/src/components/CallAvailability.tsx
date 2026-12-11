"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { listCharacters, type Character } from "@/lib/api";

/**
 * 通话设置里的「她的电话」：先选范围（全局设定或某一位角色），再改这一块的设置。
 * 全局是默认值；角色没动过的项跟随全局，动过的只对她生效。
 */

type Window = { start: string; end: string };
type Tri = "inherit" | "on" | "off";

type View = {
  auto: Tri;
  agent: Tri;
  windows: Window[];
  per_day: number;
  per_week: number;
  min_gap_minutes: number;
  decline_cooldown_minutes: number;
  miss_cooldown_minutes: number;
};

const EMPTY: View = {
  auto: "inherit",
  agent: "inherit",
  windows: [],
  per_day: 1,
  per_week: 3,
  min_gap_minutes: 240,
  decline_cooldown_minutes: 360,
  miss_cooldown_minutes: 1440,
};

const MIN_MINUTES = 30;
/** 角色的频率与冷却存成这个值时跟随全局（后端 `call_settings.INHERIT`）。 */
const INHERIT = -1;
type Frequency = "per_day" | "per_week" | "min_gap_minutes" | "decline_cooldown_minutes" | "miss_cooldown_minutes";
const FREQUENCIES: Frequency[] = ["per_day", "per_week", "min_gap_minutes", "decline_cooldown_minutes", "miss_cooldown_minutes"];

function toMinutes(value: string): number {
  const matched = /^(\d{1,2}):(\d{2})$/.exec((value || "").trim());
  if (!matched) return 0;
  const hour = Number(matched[1]);
  const minute = Number(matched[2]);
  if (minute > 59) return 0;
  if (hour === 24 && minute === 0) return 1440;
  if (hour > 23) return 0;
  return hour * 60 + minute;
}

function toClock(value: string): string {
  // 手输 24:00 当作一天结束，落到 23:59；后端把 24:00 解析成 0，直接送过去会变成零点。
  const total = toMinutes(value);
  const minutes = total >= 1440 ? 23 * 60 + 59 : total;
  return `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
}

function span(window: Window): number {
  const start = toMinutes(window.start);
  const end = toMinutes(window.end);
  return end >= start ? end - start : end + 1440 - start;
}

function segments(window: Window): Array<[number, number]> {
  const start = toMinutes(window.start);
  const end = toMinutes(window.end);
  return end >= start ? [[start, end]] : [[start, 1440], [0, end]];
}

function overlaps(a: Window, b: Window): boolean {
  return segments(a).some(([as, ae]) => segments(b).some(([bs, be]) => as < be && bs < ae));
}

/** 加一条时段时找一个空着的整点小时（从 9 点往后绕一圈），没有就找半小时；都没有返回 null。 */
function freeWindow(windows: Window[]): Window | null {
  const clock = (minutes: number) => toClock(`${Math.floor((minutes % 1440) / 60)}:${String(minutes % 60).padStart(2, "0")}`);
  for (const length of [60, 30]) {
    for (let step = 0; step < 1440; step += 30) {
      const start = (9 * 60 + step) % 1440;
      const candidate = { start: clock(start), end: clock(start + length) };
      if (!windows.some((window) => overlaps(window, candidate))) return candidate;
    }
  }
  return null;
}

function checkWindows(windows: Window[]): string | null {
  for (const window of windows) {
    if (toMinutes(window.start) >= 1440) return "开始时间要在 00:00 到 23:59 之间";
    if (window.start === window.end) return `${window.start} 开始和结束一样`;
    const minutes = span(window);
    if (minutes < MIN_MINUTES) return `${window.start}–${window.end} 只有 ${minutes} 分钟，至少要 ${MIN_MINUTES} 分钟`;
  }
  for (let i = 0; i < windows.length; i += 1) {
    for (let j = i + 1; j < windows.length; j += 1) {
      if (overlaps(windows[i], windows[j])) {
        return `${windows[i].start}–${windows[i].end} 和 ${windows[j].start}–${windows[j].end} 重叠了`;
      }
    }
  }
  return null;
}

async function readSettings(characters: string[]) {
  const query = characters.length ? `?characters=${encodeURIComponent(characters.join(","))}` : "";
  const res = await fetch(`/api/local/call-settings${query}`, { cache: "no-store" });
  if (!res.ok) throw new Error(String(res.status));
  return (await res.json()) as {
    global: View;
    characters: Record<string, { settings: View; effective: View; stored: boolean }>;
  };
}

async function writeSettings(scope: "global" | "character", characterId: string, values: Partial<View>) {
  const res = await fetch("/api/local/call-settings", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scope, character_id: characterId, values }),
  });
  if (!res.ok) {
    let detail = `保存失败（${res.status}）`;
    try {
      const data = (await res.json()) as { detail?: unknown };
      if (typeof data?.detail === "string") detail = data.detail;
    } catch {
      // 不是 JSON
    }
    throw new Error(detail);
  }
}

function TimeField({ value, onChange }: { value: string; onChange: (next: string) => void }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      if (box.current && !box.current.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  return (
    <div className="relative" ref={box}>
      <Input
        value={value}
        maxLength={5}
        className="pr-8 tabular-nums"
        onChange={(event) => onChange(event.target.value)}
        onBlur={() => onChange(toClock(value))}
      />
      <button
        type="button"
        aria-label="选整点"
        className="absolute right-1 top-1/2 -translate-y-1/2 rounded px-1.5 py-1 text-meta text-muted-foreground hover:text-foreground"
        onClick={() => setOpen((current) => !current)}
      >
        ▾
      </button>
      {open && (
        <div className="absolute left-0 right-0 top-full z-30 mt-1 max-h-36 overflow-y-auto rounded-lg border border-border bg-background p-1 shadow-lg">
          {Array.from({ length: 24 }, (_, hour) => {
            const option = `${String(hour).padStart(2, "0")}:00`;
            return (
              <button
                key={option}
                type="button"
                className="block w-full rounded px-2 py-1 text-left text-sm tabular-nums hover:bg-muted"
                onClick={() => {
                  setOpen(false);
                  onChange(option);
                }}
              >
                {option}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

function Timeline({ windows }: { windows: Window[] }) {
  return (
    <div className="relative h-9 overflow-hidden rounded-lg border border-border bg-muted/40">
      {windows.flatMap((window, index) =>
        segments(window).map(([start, end], part) => (
          <span
            key={`${index}-${part}`}
            className="absolute bottom-0 top-0 border-x border-foreground/40 bg-foreground/15"
            style={{ left: `${(start / 1440) * 100}%`, width: `${((end - start) / 1440) * 100}%` }}
          />
        )),
      )}
    </div>
  );
}

function WindowRows({
  windows,
  onChange,
  onStructural,
  onFull,
}: {
  windows: Window[];
  onChange: (next: Window[]) => void;
  onStructural: (next: Window[]) => void;
  onFull: () => void;
}) {
  return (
    <div className="flex flex-col gap-2">
      {windows.map((window, index) => (
        <div key={index} className="grid grid-cols-[1fr_auto_1fr_auto] items-center gap-2">
          <TimeField
            value={window.start}
            onChange={(next) => {
              const copy = windows.map((item, i) => (i === index ? { ...item, start: next } : item));
              onChange(copy);
            }}
          />
          <span className="text-meta text-muted-foreground">到</span>
          <TimeField
            value={window.end}
            onChange={(next) => {
              const copy = windows.map((item, i) => (i === index ? { ...item, end: next } : item));
              onChange(copy);
            }}
          />
          <Button
            type="button"
            variant="outline"
            size="icon"
            className="size-8 rounded-full text-meta"
            aria-label="删掉这个时段"
            onClick={() => onStructural(windows.filter((_, i) => i !== index))}
          >
            −
          </Button>
        </div>
      ))}
      <Button
        type="button"
        variant="outline"
        size="icon"
        className="size-8 rounded-full text-meta"
        aria-label="加一个时段"
        onClick={() => {
          const next = freeWindow(windows);
          if (next) onStructural([...windows, next]);
          else onFull();
        }}
      >
        +
      </Button>
    </div>
  );
}

function FrequencyFields({
  view,
  inherited,
  onChange,
}: {
  view: View;
  /** 看的是某个角色时传全局：留空的项跟随它，占位符里写出它的值。 */
  inherited: View | null;
  onChange: (next: Partial<View>) => void;
}) {
  const items: Array<[Frequency, string, string]> = [
    ["per_day", "每天最多", "次"],
    ["per_week", "每周最多", "次"],
    ["min_gap_minutes", "两次之间至少", "分钟"],
    ["decline_cooldown_minutes", "拒接后冷却", "分钟"],
    ["miss_cooldown_minutes", "未接后冷却", "分钟"],
  ];
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
      {items.map(([key, label, unit]) => (
        <label key={key} className="flex flex-col gap-1">
          <span className="text-meta text-muted-foreground">{label}</span>
          <span className="flex items-center gap-1">
            <Input
              type="number"
              min={0}
              value={inherited && view[key] < 0 ? "" : String(view[key])}
              placeholder={inherited ? `跟随全局（${inherited[key]}）` : undefined}
              title={inherited ? "留空跟随全局" : undefined}
              className="tabular-nums"
              onChange={(event) => {
                const raw = event.target.value.trim();
                const next = raw === "" && inherited ? INHERIT : Math.max(0, Number(raw) || 0);
                onChange({ [key]: next } as Partial<View>);
              }}
            />
            <span className="text-meta text-muted-foreground">{unit}</span>
          </span>
        </label>
      ))}
    </div>
  );
}


function ScopePicker({
  value,
  options,
  onPick,
}: {
  value: string;
  options: Array<{ value: string; label: string }>;
  onPick: (next: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement | null>(null);
  const list = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      if (box.current && !box.current.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  useEffect(() => {
    if (!open || !list.current) return;
    const selected = list.current.querySelector<HTMLElement>('[data-selected="true"]');
    selected?.scrollIntoView({ block: "nearest" });
  }, [open]);

  const label = options.find((option) => option.value === value)?.label ?? value;

  return (
    <div className="relative" ref={box}>
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        className="flex h-9 w-56 items-center justify-between rounded-lg border border-border bg-background px-3 text-sm"
        onClick={() => setOpen((current) => !current)}
      >
        <span className="truncate">{label}</span>
        <span className="ml-2 text-meta text-muted-foreground">▾</span>
      </button>
      {open && (
        <div
          ref={list}
          role="listbox"
          className="absolute left-0 top-full z-40 mt-1 w-56 overflow-y-auto rounded-lg border border-border bg-background py-1 shadow-lg"
          style={{ maxHeight: 9 * 36 }}
        >
          {options.map((option) => (
            <button
              key={option.value}
              type="button"
              role="option"
              aria-selected={option.value === value}
              data-selected={option.value === value}
              className={
                "flex w-full items-center justify-between px-3 py-2 text-left text-sm hover:bg-muted " +
                (option.value === value ? "font-medium" : "")
              }
              onClick={() => {
                onPick(option.value);
                setOpen(false);
              }}
            >
              <span className="truncate">{option.label}</span>
              {option.value === value && <span aria-hidden>✓</span>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function CallAvailability() {
  const [characters, setCharacters] = useState<Character[]>([]);
  const [scope, setScope] = useState("global");
  const [global, setGlobal] = useState<View>(EMPTY);
  const [byCharacter, setByCharacter] = useState<Record<string, { settings: View; effective: View; stored: boolean }>>({});
  const [draft, setDraft] = useState<View>(EMPTY);
  const [clipboard, setClipboard] = useState<View | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);
  const [tested, setTested] = useState("");

  const load = useCallback(async (refreshDraft?: string) => {
    const list = await listCharacters();
    setCharacters(list);
    const data = await readSettings(list.map((character) => character.id));
    setGlobal({ ...EMPTY, ...data.global });
    setByCharacter(data.characters ?? {});
    // 批量操作改了她的存档：正在看的角色的草稿也换成新的，免得接着保存时把旧值写回去。
    if (refreshDraft && refreshDraft !== "global" && data.characters?.[refreshDraft]) {
      setDraft({ ...EMPTY, ...data.characters[refreshDraft].settings });
    }
    return { list, data };
  }, []);

  useEffect(() => {
    load().then(({ data }) => {
      if (scope !== "global" && data.characters[scope]) setDraft({ ...EMPTY, ...data.characters[scope].settings });
    }).catch(() => setNotice({ text: "读取通话设置失败", ok: false }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load]);

  const flash = (text: string, ok: boolean) => {
    setNotice({ text, ok });
    window.setTimeout(() => setNotice(null), 5000);
  };

  const selectScope = (next: string) => {
    setScope(next);
    if (next === "global") setDraft({ ...EMPTY, ...global });
    else setDraft({ ...EMPTY, ...(byCharacter[next]?.settings ?? EMPTY) });
    setTested("");
  };

  const isGlobal = scope === "global";
  const current = isGlobal ? global : draft;
  const problem = checkWindows(current.windows);
  const inheritWindows = isGlobal ? [] : global.windows;

  const update = (change: Partial<View>) => {
    if (isGlobal) setGlobal({ ...global, ...change });
    else setDraft({ ...draft, ...change });
  };

  const save = async () => {
    const view = isGlobal ? global : draft;
    const bad = checkWindows(view.windows);
    if (bad) return flash(`保存失败：${bad}`, false);
    setBusy(true);
    try {
      if (isGlobal) {
        await writeSettings("global", "", { ...view, auto: view.auto === "on" ? "on" : "off", agent: view.agent === "on" ? "on" : "off" });
      } else {
        await writeSettings("character", scope, view);
      }
      await load();
      flash("已保存", true);
    } catch (error) {
      flash(String((error as Error).message ?? error), false);
    } finally {
      setBusy(false);
    }
  };

  const test = async () => {
    setTested("");
    setBusy(true);
    try {
      const res = await fetch("/api/local/call-settings/test", { method: "POST" });
      if (!res.ok) throw new Error(`测试失败（${res.status}）`);
      const data = (await res.json().catch(() => ({}))) as { ok?: boolean; message?: string };
      if (!data.ok) throw new Error(data.message || "测试失败：自检没有通过");
      setTested("测试来电功能正常");
    } catch (error) {
      flash(String((error as Error).message ?? error), false);
    } finally {
      setBusy(false);
    }
  };

  const setAutoAll = async (value: Tri) => {
    setBusy(true);
    try {
      for (const character of characters) {
        const stored = byCharacter[character.id]?.stored;
        if (!stored && value === "inherit") continue;
        await writeSettings("character", character.id, { auto: value });
      }
      await load(scope);
      flash(value === "off" ? "所有角色已关闭自动来电" : "所有角色已跟随全局", true);
    } catch (error) {
      flash(String((error as Error).message ?? error), false);
    } finally {
      setBusy(false);
    }
  };

  const makeGlobal = async () => {
    const windows = draft.windows.length ? draft.windows : global.windows;
    const bad = checkWindows(windows);
    if (bad) return flash(`设为全局失败：${bad}`, false);
    setBusy(true);
    try {
      const frequencies = Object.fromEntries(
        FREQUENCIES.map((key) => [key, draft[key] < 0 ? global[key] : draft[key]]),
      ) as Pick<View, Frequency>;
      await writeSettings("global", "", {
        auto: draft.auto === "inherit" ? global.auto : draft.auto,
        agent: draft.agent === "inherit" ? global.agent : draft.agent,
        windows,
        ...frequencies,
      });
      await load();
      flash("已把她的设置设为全局", true);
    } catch (error) {
      flash(String((error as Error).message ?? error), false);
    } finally {
      setBusy(false);
    }
  };

  const triRow = (label: string, key: "auto" | "agent") => (
    <div className="flex items-center justify-between gap-3 border-t border-border py-3 first:border-t-0">
      <span className="text-sm">{label}</span>
      <div className="flex overflow-hidden rounded-lg border border-border">
        {(["inherit", "on", "off"] as const).map((value) => (
          <button
            key={value}
            type="button"
            aria-pressed={current[key] === value}
            className={
              "border-l border-border px-3 py-1 text-meta first:border-l-0 " +
              (current[key] === value ? "bg-foreground font-medium text-background" : "text-muted-foreground hover:text-foreground")
            }
            onClick={() => update({ [key]: value } as Partial<View>)}
          >
            {value === "inherit" ? "跟随全局" : value === "on" ? "开" : "关"}
          </button>
        ))}
      </div>
    </div>
  );

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-meta text-muted-foreground">设置范围</span>
        <ScopePicker
          value={scope}
          options={[{ value: "global", label: "全局设定" }, ...characters.map((character) => ({ value: character.id, label: character.name_zh || character.name }))]}
          onPick={selectScope}
        />
        <button type="button" disabled={busy} className="text-meta text-muted-foreground hover:text-foreground disabled:opacity-50" onClick={() => void setAutoAll("off")}>全部关闭自动来电</button>
        <button type="button" disabled={busy} className="text-meta text-muted-foreground hover:text-foreground disabled:opacity-50" onClick={() => void setAutoAll("inherit")}>全部跟随全局</button>
      </div>

      <section className="rounded-xl border border-border p-4">
        <h2 className="text-subtitle text-foreground">{isGlobal ? "全局设定" : characters.find((character) => character.id === scope)?.name_zh || scope}</h2>

        {isGlobal ? (
          <>
            <div className="flex items-center justify-between border-t border-border py-3">
              <span className="text-sm">允许自动来电</span>
              <Switch checked={global.auto === "on"} onCheckedChange={(checked) => update({ auto: checked ? "on" : "off" })} />
            </div>
            <div className="flex items-center justify-between border-t border-border py-3">
              <span className="text-sm">允许自主通话</span>
              <Switch checked={global.agent === "on"} onCheckedChange={(checked) => update({ agent: checked ? "on" : "off" })} />
            </div>
          </>
        ) : (
          <>
            {triRow("自动来电", "auto")}
            {triRow("自主通话", "agent")}
          </>
        )}

        <div className="border-t border-border py-3">
          <div className="text-sm">{isGlobal ? "可来时段" : "她的时段"}</div>
          <p className="text-meta text-muted-foreground">
            {isGlobal
              ? "24 小时制，每条至少 30 分钟，可以跨零点。"
              : `留空表示跟随全局${inheritWindows.length ? `：${inheritWindows.map((window) => `${window.start}–${window.end}`).join("、")}` : ""}。`}
          </p>
          <div className="mt-2">
            <Timeline windows={current.windows.length ? current.windows : inheritWindows} />
          </div>
          <WindowRows
            windows={current.windows}
            onChange={(next) => update({ windows: next })}
            onStructural={(next) => update({ windows: next })}
            onFull={() => flash("一天里已经没有空着的半小时了", false)}
          />
          {problem && <p className="mt-2 text-meta text-destructive">{problem}</p>}
          {!problem && !current.windows.length && <p className="mt-2 text-meta text-muted-foreground">{isGlobal ? "没有时段，她不会自动打来" : inheritWindows.length ? "现在跟随全局时段" : "全局也没有时段，她不会自动打来"}</p>}
        </div>

        <div className="border-t border-border py-3">
          <FrequencyFields view={current} inherited={isGlobal ? null : global} onChange={update} />
        </div>

        <div className="flex flex-wrap items-center gap-2 border-t border-border pt-3">
          <Button disabled={busy} onClick={() => void save()}>保存</Button>
          {isGlobal ? (
            <Button variant="outline" disabled={busy} onClick={() => void test()}>测试来电功能</Button>
          ) : (
            <>
              <button type="button" disabled={busy} className="text-meta text-muted-foreground hover:text-foreground disabled:opacity-50" onClick={() => void makeGlobal()}>设为全局</button>
              <button type="button" className="text-meta text-muted-foreground hover:text-foreground" onClick={() => setClipboard({ ...draft })}>复制设置</button>
              <button type="button" className="text-meta text-muted-foreground hover:text-foreground" disabled={!clipboard} onClick={() => clipboard && setDraft({ ...clipboard, windows: clipboard.windows.map((window) => ({ ...window })) })}>粘贴设置</button>
            </>
          )}
          {notice && <span className={"text-meta " + (notice.ok ? "text-muted-foreground" : "text-destructive")}>{notice.text}</span>}
          {tested && <span className="text-meta text-muted-foreground">{tested}</span>}
        </div>
      </section>
    </div>
  );
}
