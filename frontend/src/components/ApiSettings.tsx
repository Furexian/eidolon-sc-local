"use client";

import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { HideIcon, ShowIcon } from "@/theme/icons";

/**
 * 设置「API 接入」：纯本地部署，玩家自己准备各功能的接口密钥。
 * 每项只有一个输入框：API Key。需要配套参数的一律用默认值补齐，不在这里让用户选。
 */

type Card = {
  /** 测试后端用的服务名。 */
  service: string;
  title: string;
  /** 这个功能缺了会怎样。 */
  missing: string;
  /** 这一栏用哪家服务、API Key 去哪拿。 */
  hint: string;
  /** 提交时写进 .env 的内容（key 由输入框提供）。 */
  env: (key: string) => Record<string, string>;
};

const CARD_LIST: Card[] = [
  {
    service: "chat",
    title: "对话模型",
    hint: "使用 DeepSeek 的接口（默认 https://api.deepseek.com/v1，模型 deepseek-chat）。换其他服务商请在 runtime\\.env 里修改 CHAT_LLM_BASE_URL 和 CHAT_LLM_MODEL。",
    missing: "必需。缺少时无法进行文字对话。",
    env: (key) => ({
      CHAT_LLM_API_KEY: key,
      CHAT_LLM_BASE_URL: "https://api.deepseek.com/v1",
      CHAT_LLM_MODEL: "deepseek-chat",
    }),
  },
  {
    service: "tts",
    title: "语音合成",
    hint: "使用 Fish Audio 的接口。",
    missing: "缺少时，通话只能显示字幕，没有语音。",
    env: (key) => ({ FISH_AUDIO_API_KEY: key, FISH_AUDIO_MODEL: "s2.1-pro-free" }),
  },
  {
    service: "stt",
    title: "语音识别",
    hint: "使用阿里云百炼的接口。",
    missing: "缺少时，通话中只能使用键盘输入。",
    env: (key) => ({ DASHSCOPE_API_KEY: key, STT_PROVIDER: "bailian" }),
  },
  {
    service: "embedding",
    title: "记忆",
    hint: "使用硅基流动（SiliconFlow）的接口，用于向量化与记忆检索。",
    missing: "缺少时，她无法记住你们聊过的内容。",
    env: (key) => ({ SILICONFLOW_API_KEY: key }),
  },
  {
    service: "judge",
    title: "好感度判断",
    hint: "这一栏写入当前判断服务的 API Key：默认判断服务是 Jev（经 OpenRouter）；.env 里设了 JUDGE_PROVIDER=cloudflare 时写入 Cloudflare 的 Token（还需 CLOUDFLARE_ACCOUNT_ID）；设为 bailian 时写入百炼的 Key（还需 BAILIAN_JUDGE_WORKSPACE_ID）。",
    missing: "缺少时，好感度、主动挂断与结束对话的判断将会停用。",
    env: (key) => ({ BAILIAN_JUDGE_API_KEY: key, JUDGE_PROVIDER: "bailian" }),
  },
  {
    service: "image",
    title: "生图",
    hint: "使用 NovelAI 官方接口。使用第三方中转时，请在 runtime\\.env 里设置 NOVELAI_BASE_URL、NOVELAI_API_FORMAT 和 NOVELAI_MODEL。",
    missing: "缺少时，她无法发送照片。",
    env: (key) => ({ NOVELAI_API_KEY: key }),
  },
];

const KEY_OF: Record<string, string> = {
  chat: "CHAT_LLM_API_KEY",
  tts: "FISH_AUDIO_API_KEY",
  stt: "DASHSCOPE_API_KEY",
  embedding: "SILICONFLOW_API_KEY",
  judge: "BAILIAN_JUDGE_API_KEY",
  image: "NOVELAI_API_KEY",
};

type TestResult = { ok: boolean | null; message: string };

type Note = { text: string; ok: boolean; key: number };
/** 反馈窗口在每一项的输入框上方出现，五秒后自己消失。 */
const NOTE_MS = 5000;

export function ApiSettings() {
  const [values, setValues] = useState<Record<string, string>>({});
  const [envPath, setEnvPath] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [notes, setNotes] = useState<Record<string, Note>>({});
  const timers = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
  const seq = useRef(0);
  // 密钥默认遮住，点眼睛才显示这一项（截图、录屏、旁边有人时不会露出来）
  const [shown, setShown] = useState<Record<string, boolean>>({});

  useEffect(() => {
    const running = timers.current;
    return () => {
      Object.values(running).forEach((timer) => clearTimeout(timer));
    };
  }, []);

  /** 在某一项的输入框上方弹一条反馈，五秒后淡出并移除。 */
  const showNote = (service: string, text: string, ok: boolean) => {
    seq.current += 1;
    const key = seq.current;
    setNotes((current) => ({ ...current, [service]: { text, ok, key } }));
    if (timers.current[service]) clearTimeout(timers.current[service]);
    timers.current[service] = setTimeout(() => {
      setNotes((current) => {
        if (!current[service] || current[service].key !== key) return current;
        const next = { ...current };
        delete next[service];
        return next;
      });
    }, NOTE_MS);
  };

  useEffect(() => {
    fetch("/api/local/api-keys")
      .then((r) => r.json())
      .then((data) => {
        setValues((data.keys ?? {}) as Record<string, string>);
        setEnvPath(data.path ?? "");
      })
      .catch(() => {});
  }, []);

  const set = (key: string, value: string) => setValues((current) => ({ ...current, [key]: value }));

  const run = async (card: Card, verb: "save" | "test") => {
    setBusy(verb + ":" + card.service);
    const key = (values[KEY_OF[card.service]] ?? "").trim();
    const payload = card.env(key);
    try {
      if (verb === "test") {
        const res = await fetch("/api/local/test", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ service: card.service, values: payload }),
        });
        const data = (await res.json()) as TestResult;
        const mark = data.ok === true ? "✓ " : data.ok === false ? "✗ " : "… ";
        showNote(card.service, mark + data.message, data.ok !== false);
        return;
      }
      const res = await fetch("/api/local/api-keys", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ values: payload }),
      });
      if (!res.ok) {
        let detail = "";
        try {
          const data = (await res.json()) as { detail?: unknown };
          if (typeof data?.detail === "string") detail = data.detail;
        } catch {
          // 不是 JSON 就用状态码
        }
        showNote(card.service, "保存失败：" + (detail || `服务返回 ${res.status}`), false);
        return;
      }
      showNote(card.service, "已保存，后端正在重启……", true);
      for (let i = 0; i < 40; i++) {
        await new Promise((r) => setTimeout(r, 700));
        try {
          if ((await fetch("/api/health")).ok) {
            showNote(card.service, "已保存并生效。", true);
            break;
          }
        } catch {
          // 重启中
        }
      }
    } catch {
      showNote(
        card.service,
        verb === "save" ? "保存失败，请检查软件目录的写入权限。" : "测试请求失败，请检查网络连接。",
        false,
      );
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="flex flex-col gap-6 pb-8">
      <section className="flex flex-col gap-3 rounded-xl border border-destructive/40 bg-destructive/5 p-4">
        <h2 className="text-subtitle text-foreground">免责声明</h2>
        <div className="flex flex-col gap-2 text-meta leading-relaxed text-muted-foreground">
          <p>
            本页列出的接口仅用于说明本软件可与哪些服务配合使用，不代表推荐、认可或任何形式的保证。
            各服务的可用性、计费方式、服务条款及数据处理政策均由服务提供方决定，并可能随时调整，请在使用前自行查阅并判断。
          </p>
          <p>
            因密钥保管不当、费用超支、服务中断、内容不合规，或其他不可归因于作者的原因造成的损失，作者不承担责任。
            使用上述服务产生的全部费用由使用者自行承担。
          </p>
        </div>
      </section>

      <section className="flex flex-col gap-2 rounded-xl border border-border p-4">
        <h2 className="text-subtitle text-foreground">填写说明</h2>
        <ul className="flex list-disc flex-col gap-1 pl-5 text-body text-muted-foreground">
          <li>每项只需填写对应服务的 API Key，其他参数由程序按默认值补全。</li>
          <li>密钥保存在本机 .env 文件中；保存后后端会自动重启并读取，无需手动修改。</li>
          <li>密钥不会发送给作者，只会用于你选择的服务。</li>
          <li>密钥会以明文同时备份到 %USERPROFILE%\.eidolon\keys.env；删除软件目录不会删除该备份，不需要时请手动删除这两个文件。</li>
        </ul>
        {envPath && <p className="text-meta text-muted-foreground">文件位置：{envPath}</p>}
      </section>

      <style>{`
        .api-note {
          position: absolute; right: 0; bottom: calc(100% + 6px);
          z-index: 20; pointer-events: none;
          max-width: 70%;
          padding: 7px 10px; border-radius: 8px;
          font-size: 12px; line-height: 1.45; text-align: left;
          background: var(--card, #1b1b22); color: #e9e7ee;
          border: 1px solid var(--border, #33333d);
          box-shadow: 0 8px 22px rgba(0, 0, 0, 0.45);
          opacity: 0;
          animation: api-note-in-out 5s ease forwards;
        }
        .api-note-ok { color: #86efac; border-color: rgba(134, 239, 172, 0.45); }
        .api-note-err { color: #fca5a5; border-color: rgba(252, 165, 165, 0.45); }
        @keyframes api-note-in-out {
          0%   { opacity: 0; transform: translateY(5px); }
          8%   { opacity: 1; transform: translateY(0); }
          86%  { opacity: 1; transform: translateY(0); }
          100% { opacity: 0; transform: translateY(-5px); }
        }
      `}</style>

      <div className="flex flex-col gap-4">
        {CARD_LIST.map((card, index) => {
          return (
            <section key={card.service} className="flex flex-col gap-2 rounded-xl border border-border p-4">
              <h2 className="text-subtitle text-foreground">
                {index + 1}. {card.title}
              </h2>
              <p className="text-meta text-muted-foreground">{card.missing}</p>
              <p className="text-meta text-muted-foreground">{card.hint}</p>
              <label className="relative flex flex-col gap-1">
                {notes[card.service] && (
                  <span
                    key={notes[card.service].key}
                    role="status"
                    className={"api-note " + (notes[card.service].ok ? "api-note-ok" : "api-note-err")}
                  >
                    {notes[card.service].text}
                  </span>
                )}
                <span className="text-meta font-medium text-foreground">API Key</span>
                <div className="flex items-center gap-2">
                  <Input
                    type={shown[card.service] ? "text" : "password"}
                    value={values[KEY_OF[card.service]] ?? ""}
                    placeholder="粘贴 API Key"
                    onChange={(event) => set(KEY_OF[card.service], event.target.value)}
                    autoComplete="off"
                    spellCheck={false}
                    className="flex-1 font-mono"
                  />
                  <Button
                    type="button"
                    size="icon"
                    variant="ghost"
                    aria-label={shown[card.service] ? "隐藏 API Key" : "显示 API Key"}
                    aria-pressed={shown[card.service] === true}
                    onClick={() => setShown((current) => ({ ...current, [card.service]: !current[card.service] }))}
                  >
                    {shown[card.service] ? <HideIcon aria-hidden /> : <ShowIcon aria-hidden />}
                  </Button>
                </div>
              </label>
              <div className="flex items-center gap-2">
                <Button size="sm" disabled={busy !== null} onClick={() => void run(card, "save")}>
                  {busy === "save:" + card.service ? "保存中……" : "保存"}
                </Button>
                <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => void run(card, "test")}>
                  {busy === "test:" + card.service ? "测试中……" : "测试"}
                </Button>
              </div>
            </section>
          );
        })}
      </div>
    </div>
  );
}
