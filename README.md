# Eidolon-SC 本地版

和《偶像大师 闪耀色彩》的偶像实时对话的 AI 分身，全部跑在自己电脑上

文字 · 语音通话 · 表情立绘 · 跨角色记忆 · 自己的 API Key

本地版由 [Furexian](https://github.com/Furexian) 在原项目 [Eidolon-SC](https://github.com/Sallyn0225/eidolon-sc) 基础上改造，去掉登录、服务器与后台，只保留单机运行所需的部分。

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)](backend/pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Next.js](https://img.shields.io/badge/Next.js-16-000000?style=flat-square&logo=nextdotjs&logoColor=white)](frontend/package.json)
[![React](https://img.shields.io/badge/React-19-61DAFB?style=flat-square&logo=react&logoColor=black)](frontend/package.json)
[![Electron](https://img.shields.io/badge/Electron-33-47848F?style=flat-square&logo=electron&logoColor=white)](desktop/package.json)
[![License: AGPL-3.0-or-later](https://img.shields.io/badge/License-AGPL--3.0--or--later-A42E2B?style=flat-square&logo=gnu&logoColor=white)](LICENSE)

[下载](#下载) · [特性](#特性) · [快速开始](#快速开始) · [配置](#配置自己的-ai-服务) · [结构](#项目结构) · [许可](#许可证)

---

## 这是什么

以 283 事务所制作人的身份，和 28 位偶像以及事务员七草はづき打字聊天或直接打电话。她用日语回答，附中文字幕；记得你说过的事，也会在偶像之间「传开」。

和原项目的区别只有一点：**不需要服务器，不需要登录，不需要域名与证书。** 解压、双击、填上自己的 API Key 就能用，数据全部留在本机。

> [!IMPORTANT]
> 本项目是非官方的粉丝作品，与万代南梦宫及《偶像大师》系列的版权方无关，角色由 AI 扮演。剧情数据与立绘素材不随仓库分发，需要自行获取。

## 预览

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

## 特性

**和她说话**

- 🎙️ 实时语音通话：基于 WebRTC 的全双工通话，可以随时插话打断她。
- 🇯🇵 日语原声加中文字幕：保留口癖，专有名词按读音表念对。
- 🎭 会动的立绘：通话时叠上原作 Spine 立绘，会呼吸、眨眼、动嘴，随情绪换表情。
- 📷 她发照片：开口要，她按自己的样子和当时的情境拍一张发来。
- 💗 好感度与礼物：你说的话会让她亲近或疏远你，冒犯多了她会挂断电话。
- 🗓️ 日程：每周发布的工作，你排进她的一周，她知道并以此说话。
- 🌙 周期：她也有经期，体贴她有回报。
- 🍸 VA-283：她来酒吧光顾，你照她的点单调饮品。
- 💌 搭话与信：你一阵子没来她会先说话；特别的日子给你写信。

**她记得什么**

- 📖 回忆原作剧情：导入剧情库后，她只回忆自己出场过的正式经历。
- 🧠 跨角色共享记忆：对灯織说过的事，恋鐘也会知道。
- 🗂️ 历史对话：随时开新对话，旧的留着翻看。
- 🪪 制作人档案：称呼、性别、时区、生日都能改，改了自动保存。

**本地化的部分**

- 🔐 没有登录：启动就是唯一用户，不需要账号。
- 🖥️ 没有服务器：后端、界面、立绘服务都在本机，三个端口，关窗口一起退出。
- 🔑 只用自己的 Key：不经过任何中转，不限额，没有运营方的后台。
- 🧹 用完即清：退出时归档日志、清缓存，不碰聊天记录与主题图片。
- 📦 自带环境：运行包里带 Python、Node、Electron 与全部依赖，新机器不用装任何东西。

## 下载

到 [Releases](../../releases) 下载最新的运行包：

- `Eidolon-SC-local-*-win64.zip`：解压到任意目录（支持中文路径），双击 `启动游戏.bat`。
- `Eidolon-SC-source-*.zip`：源码，需要自行安装依赖后构建。

运行包解压后约 2.2 GB，里面已经有 Python 3.11、Node 22、Electron 33 和后端 102 个依赖包。

首次启动约 20 到 40 秒，之后快一些。关闭窗口时后台服务会一起退出。

## 快速开始

### 用运行包

一、解压到一个你记得住的目录，路径里有中文也行。

二、双击 `启动游戏.bat`，等窗口出来。

三、左下角齿轮 →「设置」→「API 接入」，填三项：Base URL、Model、API Key，保存。

四、保存后到「停止.bat」不方便的话，直接关掉窗口再重新启动，让后端读到新配置。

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

## 配置自己的 AI 服务

只填对话模型就能文字聊天，其余按需补：

| 功能 | 需要的配置 |
|---|---|
| 文字对话 | CHAT_LLM_BASE_URL、CHAT_LLM_API_KEY、CHAT_LLM_MODEL |
| 语音通话 | FISH_AUDIO_API_KEY 加语音识别密钥 |
| 剧情库与记忆 | 向量化服务密钥加判断模型密钥 |
| 照片 | 判断模型密钥加生图密钥 |

配置写在根目录的 `.env`，也可以在软件里改，保存后自动重启后端。

> 首次启动生成的 `.env` 里地址指向本机一个不存在的端口，这样启动时不会卡在联网检查。填了真实 Key 之后就不会再提示。

## 立绘（可选）

程序不带立绘。没有立绘也能聊天，只是通话时看不到人像。

双击 `下载立绘.bat`，它会从 ShinyColorsDB 拉取素材、生成衣装索引、裁剪启动画面用的头像。素材约 2 GB，一到两小时，支持续传。

## 项目结构

```text
Eidolon-SC-local/
├── 启动游戏.bat        启动器
├── 下载立绘.bat        拉立绘并裁剪
├── 启动须知.txt        玩家视角的说明
└── runtime/
    ├── backend/        Python 后端
    ├── frontend/       界面与构建产物
    ├── desktop/        Electron 外壳
    ├── characters/     29 位角色配置
    ├── scripts/        立绘服务与工具
    └── tools/          Python、Node、uv
```

源码仓库对应关系：`runtime/backend` 对应 `backend/`，`runtime/desktop` 对应 `desktop/`，`runtime/frontend/src` 对应 `frontend/src`。

## 更新日志

- `v1.1.0` 关系重置原子化、立绘与自拍绑定当前活动、长对话分页、Windows 运行包精简
- 关于页新增本地版仓库、原作者出处、致谢与反馈说明，以及最下面的赞助入口

## 许可证

代码以 [GNU Affero General Public License v3.0](LICENSE) 或更高版本发布。

第三方素材不在许可证范围内，条款见 [LICENSING.md](LICENSING.md)：

- Spine Runtimes：通话层立绘的播放器
- VA-11 HALL-A：酒吧的画面与配方卡，版权归 Sukeban Games
- 字体：落地页与酒吧的像素字体，适用 SIL Open Font License

原作内容（剧情、立绘、音色）不属于本项目，使用时须遵守各自来源的条款。

## 致谢

- [咲凌_Arisa](https://space.bilibili.com/85829166)：原项目 Eidolon-SC 的开源与分享，没有它就没有这个本地版
- [贫铀（ftc92）](https://github.com/duftc92)：一路的陪伴与反复纠错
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
