<div align="center">

<img src="docs/images/app-conversations.png" alt="Eidolon-SC 本地版：和 283 事务所的偶像说说话" width="100%">

**和《偶像大师 闪耀色彩》的偶像实时对话的 AI 分身，全部跑在自己电脑上**

文字 · 语音通话 · 表情立绘 · 跨角色记忆 · 自己的 API Key

**简体中文**

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)](backend/pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Next.js](https://img.shields.io/badge/Next.js-16-000000?style=flat-square&logo=nextdotjs&logoColor=white)](frontend/package.json)
[![React](https://img.shields.io/badge/React-19-61DAFB?style=flat-square&logo=react&logoColor=black)](frontend/package.json)
[![Electron](https://img.shields.io/badge/Electron-33-47848F?style=flat-square&logo=electron&logoColor=white)](desktop/package.json)
[![License: AGPL-3.0-or-later](https://img.shields.io/badge/License-AGPL--3.0--or--later-A42E2B?style=flat-square&logo=gnu&logoColor=white)](LICENSE)
[![Download](https://img.shields.io/badge/Download-1.01-26211d?style=flat-square&logo=github&logoColor=white)](https://github.com/Furexian/eidolon-sc-local/releases/download/v1.01/Eidolon-SC-local-1.01-win64.zip)

[预览](#-预览) · [特性](#-特性) · [下载](#-下载) · [快速开始](#-快速开始) · [配置](#-配置自己的-ai-服务) · [项目结构](#-项目结构) · [更新日志](#-更新日志)

</div>

---

以 **283 事务所制作人**的身份，和原作中的 28 位偶像以及事务员七草はづき打字聊天，或者直接打电话。她用日语原声回答，附上中文字幕；记得你说过的事，也会在偶像之间「传开」。

本地版由 [Furexian](https://github.com/Furexian) 在原项目 [Eidolon-SC](https://github.com/Sallyn0225/eidolon-sc) 基础上改造：**不需要服务器，不需要登录，不需要域名与证书。** 解压、双击、填上自己的 API Key 就能用，聊天记录、记忆和好感都留在本机。

> [!IMPORTANT]
> 本项目是非官方的粉丝作品，与万代南梦宫及《偶像大师》系列的版权方无关，角色由 AI 扮演。剧情数据与立绘素材不随仓库分发，需要自行获取。

## 📸 预览

<p align="center">
  <img src="docs/images/app-conversations.png" alt="对话列表：29 位角色，按最近往来排序" width="100%">
  <br>
  <sub>对话列表：29 位角色，可搜中文译名、假名、罗马字和组合名</sub>
</p>

<p align="center">
  <img src="docs/images/app-customize.png" alt="自定义页面：八个背景位" width="100%">
  <br>
  <sub>自定义：软件图标、封面、侧边栏、聊天、人物列表、玩法栏、设置列表、设置，八个背景位各管一摊</sub>
</p>

<p align="center">
  <img src="docs/images/app-about.png" alt="关于页：仓库、致谢、免责声明" width="100%">
  <br>
  <sub>关于：本地版仓库、原作者出处、致谢与反馈说明，最下面可以赞助作者</sub>
</p>

## ✨ 特性

**和她说话**

- 🎙️ **实时语音通话**：基于 WebRTC 的全双工通话，中文、日语都能说，随时可以插话打断她。
- 🇯🇵 **日语原声 + 中文字幕**：她用日语回答，保留口癖，专有名词按读音表念对。
- 🎭 **会动的立绘**：通话时叠上原作 Spine 立绘，会呼吸、眨眼、动嘴，随情绪换表情。原作出了新卡，每周同步一次就能穿。
- 📷 **她发照片**：你开口要，她按自己的样子和当时的情境拍一张发来。
- 💗 **好感度和礼物**：你说的话会让她亲近或疏远你，冒犯多了她会挂断电话、结束这段对话；每天在玩法里抽奖得到礼物送给她，她会回应。
- 🗓️ **日程**：每周发布的工作，你排进她的一周，她知道并以此说话。
- 🌙 **周期**：她也有经期，经前、经期这几天会不舒服，体贴她有回报。
- 🍸 **VA-283**：她来酒吧光顾，你照她的点单调饮品；画面和调法致敬《VA-11 HALL-A》。
- 💌 **搭话与信**：你一阵子没来，她会在对话里先说几句；特别的日子给你写信。

**她记得什么**

- 📖 **回忆原作剧情**：导入剧情库后，她只回忆自己出场过的正式经历。
- 🧠 **跨角色共享记忆**：对灯織说过的事，恋鐘也会知道；她说可以分享的事会进公共记忆，只愿意留在心里的则只有她自己知道。
- 🕰️ **记得自己说过什么**：被重新开始过的偶像，再听到自己曾经分享出去的事，会有「这真是我说的吗」的困惑，反应随性格不同。
- 🗂️ **历史对话**：随时开新对话，旧的留着翻看。
- 🪪 **制作人档案**：称呼、性别、时区、生日都能改，改了自动保存。

**本地化的部分**

- 🔐 **没有登录**：启动就是唯一用户，不需要账号。
- 🖥️ **没有服务器**：后端、界面、立绘服务都在本机，三个端口，关窗口一起退出。
- 🔑 **只用自己的 Key**：不经过任何中转，不限额，没有运营方的后台。
- 🧹 **用完即清**：退出时归档日志、清缓存，不碰聊天记录与主题图片。
- 📦 **自带环境**：运行包里带 Python、Node、Electron 与全部依赖，新机器不用装任何东西。

## 📦 下载

[**点击下载 1.01 运行包**](https://github.com/Furexian/eidolon-sc-local/releases/download/v1.01/Eidolon-SC-local-1.01-win64.zip)（约 750 MB）

也可到 [Releases](../../releases) 查看全部版本：

- `Eidolon-SC-local-1.01-win64.zip`：运行包，解压到任意目录（支持中文路径），双击 `启动游戏.vbs`。
- `Eidolon-SC-source-1.01.zip`：源码，需要自行安装依赖后构建。

运行包解压后约 2.08 GB（不含立绘），内含 Python 3.11、Node 22、Electron 33 及后端依赖。

首次启动约 20 到 40 秒，之后快一些。关闭窗口时后台服务会一起退出。

## 🚀 快速开始

### 用运行包

一、解压到一个你记得住的目录，路径里有中文也行。

二、双击 `启动游戏.vbs`，等窗口出来。全程不会弹命令窗口。

三、点击左边齿轮 →「设置」→「API 接入」，在「对话模型」一栏填入自己的 API Key 并保存（其余服务按需填写）。

四、保存后软件会自动重启后端；如果没恢复，关掉窗口再双击一次 `启动游戏.vbs`。

### 从源码

需要 Python 3.11 以上、Node 20 以上。

后端：

```bash
cd backend
uv sync
uv run --env-file=../.env eidolon serve
```

前端：

```bash
cd frontend
npm install
npm run build
node .next/standalone/server.js
```

桌面外壳：

```bash
cd desktop
npm install electron
npx electron .
```

## 🔧 配置自己的 AI 服务

最少填写「对话模型」即可进行文字对话，其余服务按需补充：

| 功能 | 服务与密钥 |
|---|---|
| 文字对话 | DeepSeek（默认 `https://api.deepseek.com/v1`，`deepseek-chat`）；换服务商需改 `.env` 的 `CHAT_LLM_*` |
| 语音合成 | Fish Audio |
| 语音识别 | 阿里云百炼 |
| 记忆 | 硅基流动（SiliconFlow） |
| 好感度判断 | 默认 Jev（经 OpenRouter）；Cloudflare 或百炼需在 `.env` 中设置 `JUDGE_PROVIDER` 及相关变量 |
| 照片 | NovelAI 官方；第三方中转需设置 `NOVELAI_BASE_URL`、`NOVELAI_API_FORMAT`、`NOVELAI_MODEL` |

运行包的配置写在 `runtime\.env`，源码构建写在根目录 `.env`；也可以在软件「设置 → API 接入」里改，保存后后端会自动重启。

各项服务在设置页都带有说明和「测试」按钮；首次启动生成的 `.env` 使用本机不存在的端口作为占位地址，这样无网络时启动不会卡在联网检查，填入真实 Key 后不再提示。

> 密钥以明文保存：`runtime\.env` 一份，`%USERPROFILE%\.eidolon\keys.env` 一份备份。把文件夹发给别人前请删除 `runtime\.env`；不想保留备份时把备份文件一并删除。

## 🎭 立绘（可选）

程序不带立绘。没有立绘也能聊天，只是通话时看不到人像。

双击 `下载立绘.vbs`，会打开一个和软件一样风格的窗口：勾选想要的偶像，点「下载所选」或「下载全部角色」。它会在后台从 ShinyColorsDB 拉取素材、生成衣装索引并渲染缩略图、裁剪启动画面用的头像；素材约 2 GB，全部下载约半小时到一小时。下载中途可以关闭，下次打开会自动续传，已下载的不会重复拉取。

## 🧩 项目结构

```text
Eidolon-SC-local/
├── 启动游戏.vbs         唯一的启动入口（双击直接开窗口，无命令窗）
├── 下载立绘.vbs         唯一的立绘下载入口（点选偶像，自动下载并裁剪）
├── 启动须知.txt         玩家视角的说明
└── runtime/
    ├── local-launcher.bat  启动器本体（隐藏在这里，双击它也能启动）
    ├── backend/        Python 后端
    ├── frontend/       界面与构建产物
    ├── desktop/        Electron 外壳
    ├── desktop-stand/  立绘下载窗口
    ├── characters/     29 位角色配置
    ├── scripts/        立绘服务与工具
    └── tools/          Python、Node、uv
```

源码仓库对应关系：`runtime/backend` 对应 `backend/`，`runtime/desktop` 对应 `desktop/`，`runtime/frontend/src` 对应 `frontend/src`。

整个文件夹可以随意移动或改名：双击新位置里的 `启动游戏.vbs`，桌面快捷方式会自动跟着改。

## 📜 更新日志

- `v1.01` 立绘下载按 CDN 缩短请求间隔，全部下载约半小时到一小时；下载窗口显示当前步骤、关闭前确认，支持自动续传；启动和下载各保留一个入口；快捷方式与图标只作用于本包；外部链接只放行 http/https；设置页补齐各项服务说明，修正生图测试地址与判断服务的 Key 保存；密钥备份位置与删除方法写入须知；移除打包机路径与开发文件
- `v1.00` 启动和下载各留一个入口，启动不再弹命令窗；立绘下载改成点选窗口；记忆加入世代、公共与私人记忆、跨世代的反应；亲密以上的越界只扣好感；礼物页与抽奖弹窗整理；来电接听与由她挂断的修复；提示词统一把玩家叫作制作人
- `v1.1.0` 关系重置原子化、立绘与自拍绑定当前活动、长对话分页、Windows 运行包精简
- 关于页新增本地版仓库、原作者出处、致谢与反馈说明，以及最下面的赞助入口

## 📄 许可证

代码以 [GNU Affero General Public License v3.0](LICENSE) 或更高版本发布。

第三方素材不在许可证范围内，条款见 [LICENSING.md](LICENSING.md)：

- Spine Runtimes：通话层立绘的播放器
- VA-11 HALL-A：酒吧的画面与配方卡，版权归 Sukeban Games
- 字体：落地页与酒吧的像素字体，适用 SIL Open Font License

原作内容（剧情、立绘、音色）不属于本项目，使用时须遵守各自来源的条款。

## 🙏 致谢

- [咲凌_Arisa](https://space.bilibili.com/85829166)：原项目 Eidolon-SC 的开源与分享，没有它就没有这个本地版
- [贫铀ftc92](https://github.com/duftc92)：一路的陪伴与反复纠错
- Zhang：来自 GPT 的支援
- [LAPLACE Eidolon](https://github.com/laplace-live/eidolon)：架构参考
- [ShinyColorsDB](https://github.com/ShinyColorsDB)：立绘素材
- [SCTranslationData](https://github.com/ShinyGroup/SCTranslationData)：剧情文本
- [Pipecat](https://github.com/pipecat-ai/pipecat)：实时语音管线
- [Fish Audio](https://fish.audio/)：语音合成
- [Soniox](https://soniox.com/)：语音识别

---

<p align="center">
  <sub>非官方粉丝作品，与版权方无关；角色由 AI 扮演。</sub>
</p>
