// 立绘下载窗口：和游戏同一个 Electron，风格也用游戏的那套。
// 窗口里点选要下载的偶像，主进程替它跑 runtime/scripts/stand_download.py，
// 输出一行行送回窗口，下载进度就在窗口里看。
const { app, BrowserWindow, ipcMain } = require("electron")
const { spawn, spawnSync } = require("node:child_process")
const fs = require("node:fs")
const path = require("node:path")

const HERE = __dirname
const RUNTIME = path.resolve(HERE, "..")
const PY = path.join(RUNTIME, "backend", ".venv", "Scripts", "python.exe")
const SCRIPT = path.join(RUNTIME, "scripts", "stand_download.py")

let win = null
let running = null

// 上次没下完的任务记在这里；下载正常结束就删掉，下次打开窗口不用再下。
const STATE = path.join(RUNTIME, "characters", ".stand-download-state.json")
const readState = () => {
  try {
    return JSON.parse(fs.readFileSync(STATE, "utf8"))
  } catch {
    return null
  }
}
const saveState = (payload) => {
  try { fs.writeFileSync(STATE, JSON.stringify(payload), "utf8") } catch { /* ignore */ }
}
const clearState = () => {
  try { fs.unlinkSync(STATE) } catch { /* ignore */ }
}

function environment() {
  return {
    ...process.env,
    PYTHONPATH: path.join(RUNTIME, "backend", "src"),
    PYTHONUTF8: "1",
    PYTHONIOENCODING: "utf-8",
  }
}

/** 关窗口或退出时，别把下载的 Python 留在后台：连同它的子进程一起结束。 */
function stopRunning() {
  const child = running
  running = null
  if (!child || !child.pid) return
  if (process.platform === "win32") {
    try {
      spawnSync("taskkill.exe", ["/PID", String(child.pid), "/T", "/F"], { windowsHide: true, stdio: "ignore" })
    } catch { /* ignore */ }
  } else {
    try { child.kill() } catch { /* ignore */ }
  }
}

/** 便携版虚拟环境记录了打包机的路径；启动时改回当前包里的 Python。 */
function preparePython() {
  const home = path.join(RUNTIME, "tools", "python311")
  if (!fs.existsSync(path.join(home, "python.exe"))) return
  const cfg = path.join(RUNTIME, "backend", ".venv", "pyvenv.cfg")
  if (!fs.existsSync(cfg)) return
  const before = fs.readFileSync(cfg, "utf8")
  const after = before.replace(/^home\s*=[^\r\n]*/m, () => "home = " + home)
  if (before !== after) fs.writeFileSync(cfg, after, "utf8")
}

function createWindow() {
  win = new BrowserWindow({
    width: 980,
    height: 740,
    minWidth: 780,
    minHeight: 560,
    frame: false,
    backgroundColor: "#f6f4f1",
    show: false,
    title: "立绘下载",
    webPreferences: {
      preload: path.join(HERE, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  })
  win.loadFile(path.join(HERE, "index.html"))
  win.once("ready-to-show", () => win.show())
  win.on("closed", () => {
    win = null
  })
}

ipcMain.handle("roster", () => new Promise((resolve, reject) => {
  const child = spawn(PY, [SCRIPT, "--list"], { env: environment(), windowsHide: true })
  let output = ""
  child.stdout.on("data", (chunk) => {
    output += chunk.toString("utf8")
  })
  child.on("error", reject)
  child.on("exit", (code) => {
    if (code !== 0) {
      reject(new Error("读取角色列表失败"))
      return
    }
    try {
      resolve(JSON.parse(output.trim()))
    } catch {
      reject(new Error("角色列表格式不对"))
    }
  })
}))

ipcMain.handle("start", (event, payload) => {
  if (running) return Promise.resolve({ ok: false, error: "已经在下载了" })
  const args = [SCRIPT]
  if (payload.all) {
    args.push("--all")
  } else {
    args.push("--ids", payload.ids.join(","))
  }
  return new Promise((resolve) => {
    // 进度条会用 \r 原地刷新，按 \r 和 \n 都切，才能实时更新。
    let buffered = ""
    const send = (line) => {
      const text = line.replace(/\s+$/, "")
      if (text && win && !win.isDestroyed()) win.webContents.send("log", text)
    }
    const feed = (chunk) => {
      buffered += chunk.toString("utf8")
      const parts = buffered.split(/\r\n|\r|\n/)
      buffered = parts.pop() ?? ""
      for (const part of parts) send(part)
    }
    saveState(payload)
    const child = spawn(PY, args, { env: environment(), windowsHide: true })
    running = child
    child.stdout.on("data", feed)
    child.stderr.on("data", feed)
    child.on("error", (error) => {
      running = null
      send("启动失败：" + error.message)
      resolve({ ok: false, error: error.message })
    })
    child.on("exit", (code) => {
      if (buffered.trim()) send(buffered)
      buffered = ""
      if (running === child) running = null
      if (code === 0) clearState()
      send("—— 结束（退出码 " + code + "）——")
      resolve({ ok: code === 0, code })
    })
  })
})

ipcMain.handle("resume-state", () => readState())

ipcMain.on("close", () => app.quit())
ipcMain.on("minimize", () => win && win.minimize())

// 退出前先把她下载的孩子收掉。
app.on("before-quit", stopRunning)
app.on("window-all-closed", () => app.quit())
app.whenReady().then(() => {
  preparePython()
  createWindow()
})
