// Eidolon-SC 桌面客户端：拉起本机服务，把网页装进无边框窗口，顶部留一条自己的窗口条。
const { app, BrowserWindow, Menu, shell, ipcMain } = require('electron')
const { spawn, spawnSync } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')
const http = require('node:http')
const net = require('node:net')
const { parseEnv } = require('node:util')

const children = new Map()
let win = null
let quitting = false
const CAPTURING = !!process.env.EIDOLON_CAPTURE

function resolveRoot() {
  const here = path.dirname(process.execPath)
  // 发布包里 root.txt 写的是相对 exe 的位置（通常就是 "..\\.."），复制到哪都能用；
  // 老包里可能是绝对路径，仍然认，方便本地调试。
  const marker = path.join(here, "root.txt")
  try {
    if (fs.existsSync(marker)) {
      const value = fs.readFileSync(marker, "utf8").trim()
      if (value) return path.resolve(here, value)
    }
  } catch { /* 读不到就按默认推 */ }
  if (app.isPackaged) return path.resolve(here, "..", "..")
  return path.resolve(__dirname, "..")
}

const ROOT = resolveRoot()
const APP = fs.existsSync(path.join(ROOT, 'app', 'backend')) ? path.join(ROOT, 'app') : ROOT
const backendDir = path.join(APP, 'backend')
const envFile = process.env.EIDOLON_ENV_FILE || path.join(APP, '.env')
const frontendDir = path.join(ROOT, 'frontend')
const FRONTEND = fs.existsSync(path.join(frontendDir, 'server.js')) ? frontendDir : path.join(frontendDir, '.next', 'standalone')
const LOGS = path.join(ROOT, 'logs')
const NODE = process.execPath
const PY = path.join(backendDir, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
function scriptPath(name) {
  return [path.join(APP, 'scripts', name), path.join(ROOT, 'scripts', name), path.join(ROOT, name)].find(p => fs.existsSync(p))
}
const STAND_URL = 'http://127.0.0.1:8765'
const WEB_URL = 'http://127.0.0.1:3000'

fs.mkdirSync(LOGS, { recursive: true })

function check(url) {
  return new Promise((resolve) => {
    const req = http.get(url, { timeout: 1500 }, (res) => {
      res.resume()
      resolve(res.statusCode >= 200 && res.statusCode < 400)
    })
    req.on('error', () => resolve(false))
    req.on('timeout', () => { req.destroy(); resolve(false) })
  })
}

/** 出问题时在程序最外层写一份「报错日志.txt」，普通日志仍留在 logs\ 里。 */
const CRASH_LOG = path.join(ROOT, "..", "报错日志.txt")
function logCrash(what, detail) {
  try {
    const text = "[" + new Date().toLocaleString() + "] " + what + "\r\n" + (detail && detail.stack ? detail.stack : String(detail || "")) + "\r\n\r\n"
    fs.appendFileSync(CRASH_LOG, text, "utf8")
  } catch { /* 写不进去就算了 */ }
}
process.on("uncaughtException", (e) => logCrash("主进程异常", e))
process.on("unhandledRejection", (e) => logCrash("未处理的异步异常", e))

function startProcess(name, file, args, cwd, extraEnv, logName) {
  // 上一次退出时 logs 可能被清掉了，这里补建，免得写日志失败
  try { fs.mkdirSync(LOGS, { recursive: true }) } catch { /* ignore */ }
  const out = fs.openSync(path.join(LOGS, logName + '.log'), 'a')
  const err = fs.openSync(path.join(LOGS, logName + '.err.log'), 'a')
  let child
  try {
    child = spawn(file, args, { cwd, env: { ...process.env, ...extraEnv }, windowsHide: true, stdio: ['ignore', out, err] })
  } finally {
    fs.closeSync(out)
    fs.closeSync(err)
  }
  children.set(name, child)
  child.on('error', error => {
    child.startError = error
    if (children.get(name) === child) children.delete(name)
    logCrash(name + ' 启动失败', error)
  })
  child.on('exit', (code, signal) => {
    if (children.get(name) === child) children.delete(name)
    if (!quitting && !child.stopping && (code !== 0 || signal)) logCrash(name + ' 异常退出', '见 logs/' + logName + '.err.log')
  })
  return child
}

/**
 * 关闭前清理：把日志、缓存、临时文件扫掉，下次打开更干净、也更快。
 * 只删「能再生的东西」——数据库、你的主题图片、聊天记录一律不碰。
 */
function sweepOnExit() {
  // 先把这次的日志按时间归档，出问题还能查；只留最近 5 份
  try {
    const archiveRoot = path.join(ROOT, "logs-archive")
    if (fs.existsSync(LOGS) && fs.readdirSync(LOGS).length > 0) {
      const d = new Date()
      const pad = (n) => String(n).padStart(2, "0")
      const stamp = `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`
      const dest = path.join(archiveRoot, "run-" + stamp)
      fs.mkdirSync(dest, { recursive: true })
      for (const name of fs.readdirSync(LOGS)) {
        try { fs.copyFileSync(path.join(LOGS, name), path.join(dest, name)) } catch { /* ignore */ }
      }
      const runs = fs.readdirSync(archiveRoot).sort()
      while (runs.length > 5) {
        const gone = runs.shift()
        try { fs.rmSync(path.join(archiveRoot, gone), { recursive: true, force: true }) } catch { /* ignore */ }
      }
    }
  } catch { /* ignore */ }
  // 保留前端构建缓存和浏览器缓存，避免每次启动都重建。
  try { fs.rmSync(LOGS, { recursive: true, force: true }) } catch { /* ignore */ }
  // 注意：不要删 data/ 下的 .db-wal / .db-shm。
  // 后端是被强制结束的（来不及 checkpoint），最近写入的聊天、记忆、好感度都还在 WAL 里，
  // 删掉 WAL 就等于丢数据；SQLite 下次打开时会自己把 WAL 合回主库并清理。（见 HANDOFF-20261206.md）
}

function stopChild(child) {
  if (!child?.pid || child.exitCode !== null || child.signalCode !== null || child.stopping) return
  child.stopping = true
  if (process.platform === 'win32') {
    const stopped = spawnSync('taskkill.exe', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' })
    if (stopped.status === 0) return
  }
  child.kill()
}

function killChildren() {
  for (const child of children.values()) stopChild(child)
}

async function requireFreePort(port, releaseTimeout = 0) {
  const deadline = Date.now() + releaseTimeout
  do {
    const free = await new Promise(resolve => {
      const probe = net.connect({ host: '127.0.0.1', port })
      function finish(available) {
        probe.destroy()
        resolve(available)
      }
      probe.once('connect', () => finish(false))
      probe.once('error', error => finish(error.code === 'ECONNREFUSED'))
      probe.setTimeout(750, () => finish(false))
    })
    if (free) return
    if (Date.now() >= deadline) break
    await new Promise(resolve => setTimeout(resolve, 150))
  } while (true)
  throw new Error(`本机端口 ${port} 已被占用或无法使用，请关闭占用程序后重试。`)
}

/** 第一次运行没有 .env：照着 .env.example 生成一份，占位值让后端能起来，玩家再去设置里填 Key。 */
function ensureEnvFile() {
  if (fs.existsSync(envFile)) return
  const sample = path.join(APP, ".env.example")
  let text = ""
  try {
    if (fs.existsSync(sample)) text = fs.readFileSync(sample, "utf8")
  } catch { /* 没有示例就写最小的一份 */ }
  // 示例里往往全是注释和空值：补上能启动的占位值，玩家再去设置里填真 Key。
  if (!/^\s*CHAT_LLM_API_KEY\s*=\s*\S/m.test(text)) {
    text = [
      "CHAT_LLM_API_KEY=sk-please-fill-in",
      "CHAT_LLM_BASE_URL=http://127.0.0.1:9/v1",
      "CHAT_LLM_MODEL=deepseek-chat",
      "EIDOLON_DEV_LOGIN=1",
      "",
    ].join("\r\n")
  }
  try {
    fs.mkdirSync(APP, { recursive: true })
    fs.writeFileSync(envFile, text, "utf8")
    console.log("已生成 .env（占位值，去设置里填 Key）")
  } catch (e) {
    console.error("生成 .env 失败", e)
  }
}

/** Windows 便携版的虚拟环境记录了打包机的位置；源码开发环境由 uv 自行管理。 */
function preparePython() {
  const home = path.join(ROOT, 'tools', 'python311')
  if (!fs.existsSync(path.join(home, 'python.exe'))) return
  const cfg = path.join(backendDir, '.venv', 'pyvenv.cfg')
  const before = fs.readFileSync(cfg, 'utf8')
  const after = before.replace(/^home\s*=[^\r\n]*/m, () => 'home = ' + home)
  if (before !== after) fs.writeFileSync(cfg, after, 'utf8')
}

function startBackend() {
  const config = parseEnv(fs.readFileSync(envFile, 'utf8'))
  const assetsUrl = (config.EIDOLON_STAND_ASSETS_URL || STAND_URL).replace(/\/+$/, '')
  return startProcess('backend', PY, ['-m', 'eidolon', 'serve'], backendDir, {
    ...config, EIDOLON_ENV_FILE: envFile, EIDOLON_CHARACTERS_PATH: path.join(APP, 'characters', 'characters.toml'),
    EIDOLON_STAND_ASSETS_URL: assetsUrl,
    EIDOLON_STAND_BUILD_PATH: config.EIDOLON_STAND_BUILD_PATH || (assetsUrl === STAND_URL ? path.join(ROOT, 'app', 'corpus', 'stand') : ''),
    PYTHONPATH: path.join(backendDir, 'src'), PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1', HOST: '127.0.0.1', PORT: '8000',
  }, 'backend')
}

async function waitReady(child, url, name, seconds) {
  const deadline = Date.now() + seconds * 1000
  while (Date.now() < deadline && !quitting) {
    if (child.startError) throw child.startError
    if (child.exitCode !== null || child.signalCode !== null) break
    if (await check(url)) return
    await new Promise(resolve => setTimeout(resolve, 75))
  }
  throw new Error(`${name} 启动失败，请查看 logs/${name}.err.log`)
}

async function bringUp(status) {
  ensureEnvFile()
  preparePython()
  const stand = scriptPath('serve_stand.py')
  const standRoot = path.join(ROOT, 'app', 'corpus', 'stand')
  await Promise.all((stand ? [8000, 3000, 8765] : [8000, 3000]).map(port => requireFreePort(port)))
  status('正在启动本地服务……')
  const backend = startBackend()
  const web = startProcess('frontend', NODE, ['server.js'], FRONTEND, {
    ELECTRON_RUN_AS_NODE: '1', BACKEND_URL: 'http://127.0.0.1:8000', HOSTNAME: '127.0.0.1',
    PORT: '3000', EIDOLON_STAND_ASSETS_URL: parseEnv(fs.readFileSync(envFile, 'utf8')).EIDOLON_STAND_ASSETS_URL || STAND_URL,
  }, 'frontend')
  const ready = [waitReady(backend, 'http://127.0.0.1:8000/api/health', 'backend', 90), waitReady(web, WEB_URL + '/', 'frontend', 45)]
  if (stand) {
    fs.mkdirSync(standRoot, { recursive: true })
    const child = startProcess('stand', PY, [stand], ROOT, { EIDOLON_STAND_ROOT: standRoot }, 'stand')
    ready.push(waitReady(child, STAND_URL + '/', 'stand', 30))
  }
  await Promise.all(ready)
  watchEnv()
}

const CHROME_JS = `
(function () {
  if (window.__eidChrome) return;
  window.__eidChrome = true;

  function characterId() {
    var m = location.pathname.match(/\\/conversation\\/([^\\/?#]+)/);
    return m ? decodeURIComponent(m[1]) : null;
  }

  function ensureModalCss() {
    if (document.getElementById('__eid_modal_css')) return;
    var css = document.createElement('style');
    css.id = '__eid_modal_css';
    css.textContent =
      '#__eid_modal{position:fixed;inset:0;z-index:2147483646;display:flex;align-items:center;justify-content:center;' +
        'background:rgba(0,0,0,.62);backdrop-filter:blur(2px);}' +
      '#__eid_modal .box{width:400px;border-radius:14px;background:#17171c;border:1px solid rgba(255,255,255,.1);' +
        'padding:22px 22px 16px;color:#e9e7ee;font:14px/1.7 "Microsoft YaHei UI",sans-serif;box-shadow:0 24px 70px rgba(0,0,0,.6);}' +
      '#__eid_modal h3{margin:0 0 10px;font-size:16px;font-weight:600;color:#ffbad6;}' +
      '#__eid_modal p{margin:0 0 6px;color:rgba(255,255,255,.72);}' +
      '#__eid_modal ul{margin:8px 0 14px;padding-left:18px;color:rgba(255,255,255,.6);}' +
      '#__eid_modal .cardopt{display:flex;align-items:center;gap:10px;margin:12px 0 6px;padding:10px;' +
        'border:1px solid rgba(255,255,255,.12);border-radius:10px;background:rgba(255,255,255,.03);}' +
      '#__eid_modal .cardopt.disabled{opacity:.45;}' +
      '#__eid_modal .cardopt img{width:42px;height:42px;border-radius:8px;object-fit:cover;flex:0 0 auto;cursor:help;' +
        'box-shadow:0 4px 14px rgba(0,0,0,.45);transition:transform .18s;}' +
      '#__eid_modal .cardopt img:hover{transform:scale(1.08);}' +
      '#__eid_modal .cardopt label{display:flex;align-items:center;gap:8px;cursor:pointer;color:#e9e7ee;font-size:13px;}' +
      '#__eid_modal .cardopt input{width:15px;height:15px;accent-color:#c9333f;cursor:pointer;}' +
      '#__eid_modal .cardopt .left{margin-left:auto;color:rgba(255,255,255,.42);font-size:12px;}' +
      '#__eid_modal .row{display:flex;justify-content:flex-end;gap:10px;margin-top:14px;}' +
      '#__eid_modal button{padding:8px 16px;border-radius:8px;border:1px solid rgba(255,255,255,.16);' +
        'background:transparent;color:#e9e7ee;font:13px "Microsoft YaHei UI",sans-serif;cursor:pointer;}' +
      '#__eid_modal button:hover{background:rgba(255,255,255,.1);}' +
      '#__eid_modal button.danger{background:#c9333f;border-color:#c9333f;color:#fff;}' +
      '#__eid_modal button.danger:hover{background:#e04552;}' +
      '#__eid_card_tip{position:fixed;z-index:2147483647;max-width:280px;padding:8px 12px;border-radius:9px;' +
        'background:rgba(20,20,26,.97);border:1px solid rgba(255,255,255,.14);color:#e9e7ee;' +
        'font:12px/1.7 "Microsoft YaHei UI",sans-serif;box-shadow:0 12px 32px rgba(0,0,0,.55);' +
        'opacity:0;pointer-events:none;transition:opacity .18s;}' +
      '#__eid_card_tip.on{opacity:1;}';
    document.head.appendChild(css);
  }

  function closeModal() {
    var m = document.getElementById('__eid_modal');
    if (m) m.remove();
    var tip = document.getElementById('__eid_card_tip');
    if (tip) tip.remove();
  }

  function openModal() {
    if (document.getElementById('__eid_modal')) return;
    var cid = characterId();
    if (!cid) return;
    ensureModalCss();
    var resetId = crypto.randomUUID();
    var current = fetch('/api/conversations/current?character_id=' + encodeURIComponent(cid), { cache: 'no-store' })
      .then(function (r) { if (!r.ok) throw new Error(); return r.json(); })
      .then(function (conversation) { return { id: conversation ? conversation.id : null }; })
      .catch(function () { return null; });

    var wrap = document.createElement('div');
    wrap.id = '__eid_modal';
    wrap.innerHTML =
      '<div class="box">' +
      '<h3>重置与她的关系？</h3>' +
      '<p>不勾选重置卡时，会删掉：</p>' +
      '<ul><li>你们之间的这段对话记录</li><li>由她记下的关于你的事</li><li>她对你积累的好感度</li></ul>' +
      '<div class="cardopt" id="__eid_cardopt">' +
      '<img id="__eid_card_img" src="/reset-card/reset-card.webp" alt="">' +
      '<label><input type="checkbox" id="__eid_use_card"> 用一张重置卡</label>' +
      '<span class="left" id="__eid_card_left"></span>' +
      '</div>' +
      '<div class="row"><button id="__eid_cancel">取消</button><button id="__eid_ok" class="danger">确认重置</button></div>' +
      '</div>';
    document.documentElement.appendChild(wrap);

    var img = wrap.querySelector('#__eid_card_img');
    img.addEventListener('mouseenter', function () {
      var tip = document.getElementById('__eid_card_tip');
      if (!tip) {
        tip = document.createElement('div');
        tip.id = '__eid_card_tip';
        document.documentElement.appendChild(tip);
      }
      tip.textContent = '\u795e\u79d8\u7684\u5c0f\u9053\u5177\uff0c\u80fd\u591f\u5728\u4fdd\u7559\u8bb0\u5fc6\u7684\u524d\u63d0\u4e0b\uff0c\u91cd\u7f6e\u597d\u611f\u5230\u4fe1\u4efb\u9636\u6bb5';
      var r = img.getBoundingClientRect();
      tip.style.left = Math.round(r.left) + 'px';
      tip.style.top = Math.round(r.top - 34) + 'px';
      tip.classList.add('on');
    });
    img.addEventListener('mouseleave', function () {
      var tip = document.getElementById('__eid_card_tip');
      if (tip) tip.classList.remove('on');
    });

    fetch('/api/gifts')
      .then(function (r) { return r.json(); })
      .then(function (st) {
        var left = st && typeof st.reset_cards === 'number' ? st.reset_cards : 0;
        var box = wrap.querySelector('#__eid_cardopt');
        var cb = wrap.querySelector('#__eid_use_card');
        wrap.querySelector('#__eid_card_left').textContent = '\u5269 ' + left + ' \u5f20';
        if (!left) {
          box.classList.add('disabled');
          cb.disabled = true;
          cb.checked = false;
          wrap.querySelector('#__eid_card_left').textContent = '\u6ca1\u6709\u91cd\u7f6e\u5361';
        }
      })
      .catch(function () {});

    wrap.addEventListener('click', function (e) { if (e.target === wrap) closeModal(); });
    wrap.querySelector('#__eid_cancel').onclick = closeModal;
    wrap.querySelector('#__eid_ok').onclick = async function () {
      var ok = wrap.querySelector('#__eid_ok');
      var useCard = wrap.querySelector('#__eid_use_card').checked;
      ok.disabled = true;
      ok.textContent = '\u5904\u7406\u4e2d\u2026\u2026';
      try {
        if (useCard) {
          var res = await fetch('/api/gifts/resets?force=1', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ character_ids: [cid] }),
          });
          if (!res.ok) throw new Error('\u91cd\u7f6e\u5361\u6ca1\u7528\u6210\uff08' + res.status + '\uff09');
          closeModal();
          try { sessionStorage.setItem('__eid_transition', '1') } catch (e) {}
          location.reload();
          return;
        }
        var snapshot = await current;
        if (!snapshot) throw new Error('读取当前对话失败，请重新打开重置窗口');
        var reset = await fetch('/api/characters/' + encodeURIComponent(cid) + '/relationship/reset', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ current_id: snapshot.id, request_id: resetId }),
        });
        if (!reset.ok) {
          var detail = await reset.json().catch(function () { return {}; });
          throw new Error(detail.detail || ('服务暂时不可用（' + reset.status + '），请重试'));
        }
        closeModal();
        try { sessionStorage.setItem('__eid_transition', '1') } catch (e) {}
        location.reload();
      } catch (err) {
        ok.disabled = false;
        ok.textContent = '\u786e\u8ba4\u91cd\u7f6e';
        alert('\u91cd\u7f6e\u5931\u8d25\uff1a' + err);
      }
    };
  }

  // 对话页的 ⋯ 菜单里加一项「重置关系」
  function decorateMenus() {
    if (!characterId()) return;
    var menus = document.querySelectorAll('[role="menu"]');
    for (var i = 0; i < menus.length; i++) {
      var m = menus[i];
      if (m.querySelector('#__eid_reset_item')) continue;
      var sib = m.querySelector('[role="menuitem"]');
      if (!sib) continue;
      var item = document.createElement('div');
      item.id = '__eid_reset_item';
      item.setAttribute('role', 'menuitem');
      item.tabIndex = -1;
      item.className = sib.className;
      item.style.color = 'light-dark(#b42335, #ff8f8f)';
      item.style.cursor = 'pointer';
      item.style.display = 'flex';
      item.style.alignItems = 'center';
      item.style.gap = '8px';
      item.innerHTML =
        '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor"' +
        ' stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
        '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/></svg>' +
        '<span>\u91cd\u7f6e\u5173\u7cfb</span>';
      item.onclick = function (e) { e.stopPropagation(); e.preventDefault(); openModal(); };
      m.appendChild(item);
    }
  }

  new MutationObserver(function () { decorateMenus(); }).observe(document.body, { childList: true, subtree: true });
  decorateMenus();

  // 新页面准备好了：拉开过渡幕布
  try {
    var curtain = document.getElementById('__eid_curtain');
    if (curtain) {
      curtain.style.opacity = '0';
      setTimeout(function () { if (curtain.parentNode) curtain.remove(); }, 260);
    }
    sessionStorage.removeItem('__eid_transition');
  } catch (e) { /* ignore */ }

  // 兜底：合并脚本没起来时，把被藏起来的注记全部放出来
  setTimeout(function () {
    if (window.__eidGiftSummary) return;
    var notes = document.querySelectorAll('[role="note"]');
    for (var i = 0; i < notes.length; i++) notes[i].style.visibility = 'visible';
  }, 2500);
})();
`


const GIFTS_JS = `
(function () {
  if (window.__eidGiftsStarted) return;
  window.__eidGiftsStarted = true;

  var LABEL = '送她一件礼物';
  var panel = null;
  var hideTimer = null;
  var state = null;

  function currentCharacter() {
    var parts = location.pathname.split('/').filter(Boolean);
    var i = parts.indexOf('conversation');
    return i >= 0 && parts[i + 1] ? decodeURIComponent(parts[i + 1]) : null;
  }

  function css() {
    if (document.getElementById('__eid_gift_css')) return;
    var s = document.createElement('style');
    s.id = '__eid_gift_css';
    s.textContent =
      '#__eid_gift_panel{position:fixed;z-index:2147483646;width:236px;max-height:320px;overflow:auto;' +
        'background:#17171c;border:1px solid rgba(255,255,255,.12);border-radius:12px;padding:8px;' +
        'box-shadow:0 18px 48px rgba(0,0,0,.6);font:13px/1.5 "Microsoft YaHei UI",sans-serif;color:#e9e7ee;}' +
      '#__eid_gift_panel .hd{display:flex;justify-content:space-between;align-items:center;padding:2px 6px 8px;' +
        'color:rgba(255,255,255,.5);font-size:11px;letter-spacing:1px;}' +
      '#__eid_gift_panel .row{display:flex;align-items:center;justify-content:space-between;gap:8px;' +
        'padding:7px 8px;border-radius:8px;cursor:pointer;user-select:none;}' +
      '#__eid_gift_panel .row:hover{background:rgba(255,255,255,.09);}' +
      '#__eid_gift_panel .row:active{background:rgba(255,186,214,.22);}' +
      '#__eid_gift_panel .ic{display:flex;align-items:center;color:#ffbad6;flex:0 0 auto;}' +
      '#__eid_gift_panel .nm{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}' +
      '#__eid_gift_panel .ct{color:#ffbad6;font-size:12px;}' +
      '#__eid_gift_panel .empty{padding:12px 8px;color:rgba(255,255,255,.4);text-align:center;}' +
      '#__eid_gift_toast{position:fixed;z-index:2147483647;padding:6px 12px;border-radius:8px;' +
        'background:rgba(255,186,214,.96);color:#1a1a20;font:12px "Microsoft YaHei UI",sans-serif;' +
        'pointer-events:none;opacity:0;transition:opacity .2s;}' +
      '#__eid_gift_toast.on{opacity:1;}';
    document.head.appendChild(s);
  }

  function toast(text, x, y) {
    css();
    var t = document.getElementById('__eid_gift_toast');
    if (!t) {
      t = document.createElement('div');
      t.id = '__eid_gift_toast';
      document.documentElement.appendChild(t);
    }
    t.textContent = text;
    t.style.left = x + 'px';
    t.style.top = y + 'px';
    t.classList.add('on');
    clearTimeout(t.__timer);
    t.__timer = setTimeout(function () { t.classList.remove('on'); }, 900);
  }

  function closePanel() {
    if (panel && panel.parentNode) panel.parentNode.removeChild(panel);
    panel = null;
  }

  function scheduleClose() {
    clearTimeout(hideTimer);
    hideTimer = setTimeout(closePanel, 220);
  }

  function keepOpen() {
    clearTimeout(hideTimer);
  }

  function sendGift(giftId, giftName, anchorRect) {
    var cid = currentCharacter();
    if (!cid || !giftId) return;
    fetch('/api/characters/' + encodeURIComponent(cid) + '/gifts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ gift_id: giftId }),
    })
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (res) {
        var left = res && typeof res.left === 'number' ? res.left : null;
        if (left !== null) {
          var row = panel && panel.querySelector('[data-gift="' + giftId + '"] .ct');
          if (row) row.textContent = '×' + left;
        }
        try { window.dispatchEvent(new Event('eidolon:refresh')); } catch (e) { /* ignore */ }
        toast('已送出', anchorRect ? anchorRect.left : window.innerWidth / 2, anchorRect ? anchorRect.top - 28 : 40);
      })
      .catch(function () {
        toast('送出失败', anchorRect ? anchorRect.left : window.innerWidth / 2, anchorRect ? anchorRect.top - 28 : 40);
      });
  }

  function bindRow(row, giftId, giftName, anchorRect) {
    var holdDelay = null;
    var holdTimer = null;
    function stop() {
      clearTimeout(holdDelay);
      clearInterval(holdTimer);
      holdDelay = null;
      holdTimer = null;
    }
    row.addEventListener('mousedown', function (e) {
      if (e.button !== 0) return;
      e.preventDefault();
      e.stopPropagation();
      sendGift(giftId, giftName, anchorRect);
      holdDelay = setTimeout(function () {
        holdTimer = setInterval(function () { sendGift(giftId, giftName, anchorRect); }, 420);
      }, 520);
    });
    row.addEventListener('mouseup', stop);
    row.addEventListener('mouseleave', stop);
    row.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); });
  }

  function render(anchor) {
    css();
    closePanel();
    var rect = anchor.getBoundingClientRect();
    var box = document.createElement('div');
    box.id = '__eid_gift_panel';
    box.innerHTML = '<div class="hd"><span>我的礼物</span><span class="hint">点击送出 · 长按连送</span></div>';
    document.documentElement.appendChild(box);
    panel = box;

    function place() {
      if (!panel) return;
      var vw = window.innerWidth;
      var vh = window.innerHeight;
      var w = panel.offsetWidth || 236;
      var h = panel.offsetHeight || 200;
      var l = Math.min(Math.max(8, rect.left), Math.max(8, vw - w - 12));
      var t = rect.bottom + 8;
      if (t + h > vh - 8) t = rect.top - h - 8;
      if (t < 8) t = Math.max(8, vh - h - 12);
      panel.style.left = Math.round(l) + 'px';
      panel.style.top = Math.round(t) + 'px';
    }
    place();
    box.addEventListener('mouseenter', keepOpen);
    box.addEventListener('mouseleave', scheduleClose);

    Promise.all([
      fetch('/api/gifts').then(function (r) { return r.json(); }),
      fetch('/api/gifts/catalog').then(function (r) { return r.json(); }),
    ]).then(function (both) {
      var st = both[0] || {};
      var catalog = both[1] || [];
      var names = {};
      catalog.forEach(function (g) { names[g.id] = g.name; });
      var bag = st.backpack || [];
      if (!bag.length) {
        var e = document.createElement('div');
        e.className = 'empty';
        e.textContent = '还没有礼物，去抽奖台抽一份吧';
        box.appendChild(e);
        return;
      }
      bag.forEach(function (item) {
        if (!item.count) return;
        var row = document.createElement('div');
        row.className = 'row';
        row.setAttribute('data-gift', item.gift_id);
        var ic = document.createElement('span');
        ic.className = 'ic';
        var ill = document.createElement('img');
        ill.src = '/gifts/' + item.gift_id + '.webp';
        ill.alt = '';
        ill.style.cssText = 'width:24px;height:24px;border-radius:6px;object-fit:cover;display:block;background:#242430;';
        ill.onerror = function () { this.style.visibility = 'hidden'; };
        ic.appendChild(ill);
        var nm = document.createElement('span');
        nm.className = 'nm';
        nm.textContent = names[item.gift_id] || item.gift_id;
        var ct = document.createElement('span');
        ct.className = 'ct';
        ct.textContent = '×' + item.count;
        row.appendChild(ic);
        row.appendChild(nm);
        row.appendChild(ct);
        bindRow(row, item.gift_id, names[item.gift_id] || item.gift_id, rect);
        box.appendChild(row);
      });
      place();
    }).catch(function () {
      box.innerHTML += '<div class="empty">读取失败</div>';
    });
  }

  function findAnchors() {
    var all = document.querySelectorAll('button, a, [role="button"]');
    var found = [];
    for (var i = 0; i < all.length; i++) {
      var el = all[i];
      if (el.closest('#__eid_gift_panel')) continue;
      var txt = (el.textContent || '').trim();
      if (txt === LABEL || txt === '送她一份礼物') found.push(el);
    }
    return found;
  }

  function decorate() {
    var anchors = findAnchors();
    anchors.forEach(function (el) {
      if (el.__eidGiftBound) return;
      el.__eidGiftBound = true;
      el.addEventListener('mouseenter', function () { keepOpen(); render(el); });
      el.addEventListener('mouseleave', scheduleClose);
      el.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); });
      el.addEventListener('mousedown', function (e) { e.preventDefault(); e.stopPropagation(); });
    });
  }

  decorate();
  var mo = new MutationObserver(function () { decorate(); });
  mo.observe(document.body, { childList: true, subtree: true });
  setInterval(decorate, 1500);

  document.addEventListener('mousedown', function (e) {
    if (panel && !panel.contains(e.target)) scheduleClose();
  }, true);
})();
`


// （已删除：MERGE_JS——旧的礼物合并脚本，定义了但从未注入；合并已由前端自己完成）


const RESETCARD_JS = `
(function () {
  if (window.__eidResetCardStarted) return;
  window.__eidResetCardStarted = true;

  var state = { cards: 0, byName: {}, selected: {} };

  function load() {
    return fetch('/api/gifts')
      .then(function (r) { return r.json(); })
      .then(function (st) {
        state.cards = (st && st.reset_cards) || 0;
        return fetch('/api/characters').then(function (r) { return r.json(); }).then(function (list) {
          var arr = Array.isArray(list) ? list : (list.characters || []);
          arr.forEach(function (c) { if (c && c.name) state.byName[c.name] = c.id; });
        });
      })
      .catch(function () {});
  }

  function matchId(text) {
    var best = null;
    for (var name in state.byName) {
      if (text.indexOf(name) >= 0 && (!best || name.length > best.length)) best = name;
    }
    return best ? state.byName[best] : null;
  }

  function chosenIds() {
    var ids = [];
    for (var k in state.selected) {
      if (state.selected[k] && state.byName[k]) ids.push(state.byName[k]);
    }
    return ids;
  }

  function findUseButton(dialog) {
    var btns = dialog.querySelectorAll('button');
    for (var i = 0; i < btns.length; i++) {
      if ((btns[i].textContent || '').trim() === '\u4f7f\u7528') return btns[i];
    }
    return null;
  }

  // 关键：在弹窗上做捕获阶段拦截，任何情况下没选人都不会走到站点的处理
  function guard(dialog) {
    if (dialog.__eidGuarded) return;
    dialog.__eidGuarded = true;
    dialog.addEventListener('click', function (e) {
      var btn = e.target && e.target.closest ? e.target.closest('button') : null;
      if (!btn || (btn.textContent || '').trim() !== '\u4f7f\u7528') return;
      var ids = chosenIds();
      if (!ids.length) {
        e.preventDefault();
        e.stopImmediatePropagation();
        return;
      }
      e.preventDefault();
      e.stopImmediatePropagation();
      fetch('/api/gifts/resets', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ character_ids: ids }),
      })
        .then(function () { location.reload(); })
        .catch(function () { location.reload(); });
    }, true);
  }

  function enhance(dialog) {
    guard(dialog);
    var ul = dialog.querySelector('ul');
    if (!ul) return;
    var items = ul.querySelectorAll('li');

    for (var i = 0; i < items.length; i++) {
      (function (li) {
        if (li.querySelector('.__eid_pick')) return;
        var id = matchId((li.textContent || '').trim());
        if (!id) return;
        var box = document.createElement('input');
        box.type = 'checkbox';
        box.className = '__eid_pick';
        box.style.cssText = 'width:16px;height:16px;margin-right:10px;accent-color:#ff6fa5;cursor:pointer;flex:0 0 auto;';
        box.addEventListener('change', function () {
          if (box.checked && chosenIds().length >= state.cards) { box.checked = false; return; }
          state.selected[id] = box.checked;
          syncButton(dialog);
        });
        li.insertBefore(box, li.firstChild);
        li.style.cursor = 'pointer';
        li.addEventListener('click', function (e) {
          if (e.target === box) return;
          if (!box.checked && chosenIds().length >= state.cards) return;
          box.checked = !box.checked;
          box.dispatchEvent(new Event('change'));
        });
      })(items[i]);
    }
    syncButton(dialog);
  }

  function syncButton(dialog) {
    var btn = findUseButton(dialog);
    if (!btn) return;
    var ok = chosenIds().length > 0;
    btn.disabled = !ok;
    btn.style.opacity = ok ? '' : '0.45';
    btn.style.pointerEvents = ok ? '' : 'none';
  }

  function tick() {
    var dialogs = document.querySelectorAll('[role="dialog"]');
    for (var i = 0; i < dialogs.length; i++) {
      var d = dialogs[i];
      if ((d.textContent || '').indexOf('\u91cd\u7f6e\u5361') < 0) continue;
      if (!d.__eidLoaded) {
        d.__eidLoaded = true;
        load().then(function () { enhance(d); });
      } else {
        enhance(d);
      }
    }
  }

  document.addEventListener('click', function (e) {
    var el = e.target;
    var btn = el && el.closest ? el.closest('button') : null;
    if (!btn) return;
    if ((btn.textContent || '').trim() !== '\u4f7f\u7528') return;
    var dlg = btn.closest('[role="dialog"], [role="alertdialog"], [data-slot="dialog-content"]');
    if (!dlg) return;
    if ((dlg.textContent || '').indexOf('\u91cd\u7f6e\u5361') < 0) return;
    if (chosenIds().length === 0) {
      e.preventDefault();
      e.stopPropagation();
    }
  }, true);

  ['pointerdown', 'mousedown', 'pointerup', 'mouseup'].forEach(function (type) {
    document.addEventListener(type, function (e) {
      var el = e.target;
      var btn = el && el.closest ? el.closest('button') : null;
      if (!btn || (btn.textContent || '').trim() !== '\u4f7f\u7528') return;
      var dlg = btn.closest('[role="dialog"], [role="alertdialog"], [data-slot="dialog-content"]');
      if (!dlg || (dlg.textContent || '').indexOf('\u91cd\u7f6e\u5361') < 0) return;
      if (chosenIds().length === 0) {
        e.preventDefault();
        e.stopPropagation();
      }
    }, true);
  });

  try {
    new MutationObserver(function () { tick(); }).observe(document.body, { childList: true, subtree: true });
  } catch (e) { /* ignore */ }
  setInterval(tick, 350);
})();
`



function injectBar() {
  try {
    if (!win || win.isDestroyed()) return
    if (!win.webContents.getURL().startsWith(WEB_URL)) return
    win.webContents.executeJavaScript(CHROME_JS)
      .then(() => win.webContents.executeJavaScript(GIFTS_JS).catch(() => {}))
      .then(() => win.webContents.executeJavaScript(RESETCARD_JS).catch(() => {}))
      .then(() => { try { fs.appendFileSync(path.join(LOGS, 'inject.log'), 'ok ' + win.webContents.getURL() + '\n') } catch {} })
      .catch((e) => { try { fs.appendFileSync(path.join(LOGS, 'inject.log'), 'ERR ' + e + '\n') } catch {} })
  } catch { /* ignore */ }
}

ipcMain.on('win:min', () => { if (win) win.minimize() })
ipcMain.on('win:max', () => { if (win) { win.isMaximized() ? win.unmaximize() : win.maximize() } })
ipcMain.on('win:close', () => { if (win) win.close() })

/** 按当前对话的角色换图标：窗口/任务栏立刻换，桌面快捷方式一起换。 */
let currentIcon = null
let currentCharacter = null

/** 设置页上传/恢复自定义图标后立刻生效：每 2 秒看一眼 app/theme/icon.ico 有没有变。 */
function watchCustomIcon() {
  const custom = path.join(ROOT, 'app', 'theme', 'icon.ico')
  let last = null
  setInterval(() => {
    let stamp = 'none'
    try { stamp = String(fs.statSync(custom).mtimeMs) } catch { /* 没有自定义图标 */ }
    if (last !== null && stamp !== last) {
      currentIcon = null // 路径可能没变但内容变了，强制重新设置
      applyIcon(currentCharacter)
    }
    last = stamp
  }, 2000)
}

function applyIcon(characterId) {
  currentCharacter = characterId
  const custom = path.join(ROOT, 'app', 'theme', 'icon.ico')
  const iconPath = fs.existsSync(custom)
    ? custom
    : characterId
      ? path.join(ROOT, 'icons', characterId + '.ico')
      : path.join(__dirname, 'icon.ico')
  if (!fs.existsSync(iconPath)) return
  // 没有这个角色的图标（或没有 icons 目录）时，保持原来的
  if (iconPath === currentIcon) return
  currentIcon = iconPath
  try { fs.appendFileSync(path.join(LOGS, "icon.log"), new Date().toISOString() + " " + (characterId || "default") + " " + iconPath + "\r\n") } catch { /* ignore */ }
  try {
    if (win && !win.isDestroyed()) win.setIcon(iconPath)
  } catch { /* ignore */ }
  try {
    // 只改本包建的那个快捷方式；别的 Eidolon 快捷方式不碰。
    const lnk = path.join(app.getPath('desktop'), 'Eidolon-SC.lnk')
    if (fs.existsSync(lnk)) {
      const existing = shell.readShortcutLink(lnk)
      const base = String(existing.target || '').split(/[\\/]/).pop().toLowerCase()
      if (base === '启动游戏.vbs' || base === 'local-launcher.bat' || base === '启动游戏.bat') {
        shell.writeShortcutLink(lnk, 'update', { icon: iconPath })
      }
    }
  } catch { /* ignore */ }
}

/** .env 被设置页改过之后，重启后端让它读到新密钥。 */
let restarting = false
let restartAgain = false
async function restartBackend() {
  if (quitting) return
  if (restarting) { restartAgain = true; return }
  restarting = true
  try {
    do {
      restartAgain = false
      const old = children.get('backend')
      if (old?.pid && old.exitCode === null && old.signalCode === null) {
        const done = new Promise(resolve => old.once('exit', resolve))
        stopChild(old)
        await done
      }
      if (quitting) return
      await requireFreePort(8000, 5000)
      await waitReady(startBackend(), 'http://127.0.0.1:8000/api/health', 'backend', 90)
    } while (restartAgain && !quitting)
  } catch (e) { if (!quitting) logCrash('后端重启失败', e) }
  finally { restarting = false }
}

let pendingDefault = null
ipcMain.on('eidolon:character', (_event, characterId) => {
  // 进入某位角色：立刻换，不等。
  // 回到列表：等 220ms，如果这段时间里又进了另一位，就不闪默认图标。
  if (characterId) {
    if (pendingDefault) { clearTimeout(pendingDefault); pendingDefault = null }
    applyIcon(characterId)
    return
  }
  if (pendingDefault) clearTimeout(pendingDefault)
  pendingDefault = setTimeout(() => {
    pendingDefault = null
    applyIcon(null)
  }, 220)
})

/** 把当前的 .env 备份到用户目录：删包、覆盖解压、换电脑都不会把 Key 弄丢。 */
function backupEnv() {
  try {
    const home = process.env.USERPROFILE || process.env.HOME || ''
    if (!home || !fs.existsSync(envFile)) return
    const dir = path.join(home, '.eidolon')
    fs.mkdirSync(dir, { recursive: true })
    fs.copyFileSync(envFile, path.join(dir, 'keys.env'))
  } catch { /* 备份失败不影响启动 */ }
}

function watchEnv() {
  if (!fs.existsSync(envFile)) return
  backupEnv()
  let timer = null
  try {
    fs.watch(path.dirname(envFile), (_event, name) => {
      if (name && name !== path.basename(envFile)) return
      clearTimeout(timer)
      timer = setTimeout(() => {
        backupEnv()
        restartBackend()
      }, 900)
    })
  } catch { /* ignore */ }
}

function createWindow() {
  let showCoverUntil = 0
  win = new BrowserWindow({
    show: false,
    width: 1280,
    height: 860,
    minWidth: 960,
    minHeight: 640,
    backgroundColor: '#0e0e12',
    title: 'Eidolon-SC',
    icon: path.join(__dirname, 'icon.ico'),
    frame: false,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      spellcheck: false,
      preload: path.join(__dirname, 'preload.js'),
    },
  })
  win.once('ready-to-show', () => win.show())
  Menu.setApplicationMenu(null)
  watchCustomIcon()
  {
    const themeSplash = ['png', 'jpg', 'jpeg', 'webp', 'gif', 'mp4', 'webm']
      .map((ext) => path.join(ROOT, 'app', 'theme', 'splash.' + ext))
      .find((file) => fs.existsSync(file))
    // 标题配色（与设置页说明一致）：勾「自动配色」时按封面亮度选深/浅色文字（亮度由后端在上传封面时算好，
    // 存在 style.json 的 bright 里）；不勾时用玩家自己调的颜色。没换封面也照样生效。
    const LIGHT_TEXT = { title: '#ffbad6', glow: 'rgba(255,186,214,0.35)', shadow: 'rgba(0,0,0,0.8)', subtitle: 'rgba(255,255,255,0.5)' }
    const DARK_TEXT = { title: '#1b1b22', glow: 'rgba(255,255,255,0.55)', shadow: 'rgba(0,0,0,0.35)', subtitle: 'rgba(24,24,32,0.75)' }
    let style = { ...LIGHT_TEXT, auto: true }
    try {
      const stylePath = path.join(ROOT, 'app', 'theme', 'style.json')
      if (fs.existsSync(stylePath)) style = { ...style, ...JSON.parse(fs.readFileSync(stylePath, 'utf8')) }
    } catch { /* ignore */ }
    const bright = typeof style.bright === 'number' ? style.bright : 0
    const colors = style.auto ? (bright > 0.55 ? DARK_TEXT : LIGHT_TEXT) : style
    // 只把真正裁好的头像交给启动画面：只下载了部分角色时，faces.js 里仍然列着全部条目，
    // 照单全收就会出现空白圆圈。这里按 faces/ 目录里实际存在的 jpg 过一遍。
    let faceFiles = null
    try {
      faceFiles = fs.readdirSync(path.join(__dirname, 'faces'))
        .filter((name) => name.toLowerCase().endsWith('.jpg'))
        .map((name) => name.slice(0, -4))
    } catch { /* 没有 faces 目录：不传，启动画面自己决定 */ }
    const query = {
      title: colors.title,
      glow: colors.glow,
      shadow: colors.shadow,
      subtitle: colors.subtitle,
    }
    if (faceFiles) {
      query.filtered = '1'
      query.faces = faceFiles.join(',')
    }
    if (themeSplash) {
      query.splash = themeSplash
      showCoverUntil = Date.now() + 2200
    }
    win.loadFile(path.join(__dirname, 'splash.html'), { query })
  }

  win.webContents.on('console-message', (event, level, message) => {
    try { fs.appendFileSync(path.join(LOGS, 'console.log'), '[page] ' + message + '\n') } catch {}
  })
  if (process.env.EIDOLON_CAPTURE) {
    win.webContents.once('did-finish-load', () => {
      setTimeout(async () => {
        try {
          const img = await win.webContents.capturePage()
          fs.writeFileSync(process.env.EIDOLON_CAPTURE, img.toPNG())
        } catch { /* ignore */ }
        setTimeout(() => app.exit(0), 300)
      }, 50000)
    })
  }
  win.webContents.on('did-finish-load', injectBar)

  // （已删除：每 8 秒往 logs/probe.log 追加一行的调试探针）
  win.webContents.on('did-navigate-in-page', injectBar)

  win.webContents.setWindowOpenHandler(({ url }) => {
    // 对话内容由 AI 生成，不能把 file:、ms-settings: 这类协议直接交给系统。
    try {
      const { protocol } = new URL(url)
      if (protocol === 'http:' || protocol === 'https:') shell.openExternal(url)
    } catch { /* 无效 URL 直接忽略 */ }
    return { action: 'deny' }
  })
  win.webContents.on('will-navigate', (event, url) => {
    try {
      const target = new URL(url)
      const home = new URL(WEB_URL)
      if (target.origin !== home.origin) event.preventDefault()
    } catch {
      event.preventDefault()
    }
  })

  bringUp((text) => {
    try {
      win.webContents.executeJavaScript(
        `window.setStatus && window.setStatus(${JSON.stringify(text)})`,
      ).catch(() => {})
    } catch { /* ignore */ }
  }).then(async () => {
    const remaining = showCoverUntil - Date.now()
    if (remaining > 0) await new Promise((r) => setTimeout(r, remaining))
    if (win && !win.isDestroyed()) win.loadURL(WEB_URL)
  }).catch((e) => {
    if (quitting) return
    killChildren()
    logCrash('启动失败', e)
    try {
      win.webContents.executeJavaScript(
        `window.setStatus && window.setStatus(${JSON.stringify(String(e.message || e))}, true)`,
      ).catch(() => {})
    } catch { /* ignore */ }
  })
}

const primary = CAPTURING || app.requestSingleInstanceLock()
if (CAPTURING) {
  try { app.setPath('userData', path.join(LOGS, 'capture-profile')) } catch { /* ignore */ }
}
if (!primary) app.quit()
app.on('second-instance', () => {
  if (win) { if (win.isMinimized()) win.restore(); win.focus() }
})

if (primary) app.whenReady().then(() => {
  try { require('./shortcut').ensureShortcut(ROOT) } catch { /* ignore */ }
  createWindow()
})

app.on('window-all-closed', () => app.quit())
app.on('before-quit', () => {
  quitting = true
  if (primary) {
    killChildren()
    if (!CAPTURING) sweepOnExit()
  }
})
process.on('exit', () => { if (primary) killChildren() })
