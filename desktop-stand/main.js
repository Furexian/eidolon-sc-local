// 立绘下载窗口：和游戏同一个 Electron，风格也用游戏的那套。
// 窗口里点选要下载的偶像，主进程替它跑 runtime/scripts/stand_download.py，
// 输出一行行送回窗口，下载进度就在窗口里看。
const { app, BrowserWindow, ipcMain } = require("electron")
const { spawn } = require("node:child_process")
const path = require("node:path")

const HERE = __dirname
const RUNTIME = path.resolve(HERE, "..")
const PY = path.join(RUNTIME, "backend", ".venv", "Scripts", "python.exe")
const SCRIPT = path.join(RUNTIME, "scripts", "stand_download.py")

let win = null
let running = null

function environment() {
  return {
    ...process.env,
    PYTHONPATH: path.join(RUNTIME, "backend", "src"),
    PYTHONUTF8: "1",
    PYTHONIOENCODING: "utf-8",
  }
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
    const send = (line) => {
      if (line.trim() && win && !win.isDestroyed()) win.webContents.send("log", line)
    }
    const child = spawn(PY, args, { env: environment(), windowsHide: true })
    running = child
    child.stdout.on("data", (chunk) => chunk.toString("utf8").split(/\r?\n/).forEach(send))
    child.stderr.on("data", (chunk) => chunk.toString("utf8").split(/\r?\n/).forEach(send))
    child.on("error", (error) => {
      running = null
      send("启动失败：" + error.message)
      resolve({ ok: false, error: error.message })
    })
    child.on("exit", (code) => {
      running = null
      send("—— 结束（退出码 " + code + "）——")
      resolve({ ok: code === 0, code })
    })
  })
})

ipcMain.on("close", () => app.quit())
ipcMain.on("minimize", () => win && win.minimize())

app.whenReady().then(createWindow)
app.on("window-all-closed", () => app.quit())
