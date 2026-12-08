"use strict"

// 第一次运行时在桌面建一个快捷方式；建过就不再检查。
// 标记文件放在 %APPDATA%\Eidolon-SC\.shortcut-done，删掉它就能再建一次。

const fs = require("node:fs")
const path = require("node:path")
const { shell } = require("electron")

function ensureShortcut(root) {
  try {
    const markerDir = path.join(process.env.APPDATA || "", "Eidolon-SC")
    const marker = path.join(markerDir, ".shortcut-done")
    if (fs.existsSync(marker)) return

    const desktop = path.join(process.env.USERPROFILE || "", "Desktop")
    const packageRoot = path.resolve(root, "..")
    const launcher = path.join(packageRoot, "启动游戏.bat")
    if (!fs.existsSync(desktop) || !fs.existsSync(launcher)) return

    const themeIcon = path.join(root, "app", "theme", "icon.ico")
    const icon = fs.existsSync(themeIcon) ? themeIcon : path.join(__dirname, "icon.ico")
    const lnk = path.join(desktop, "Eidolon-SC.lnk")

    if (!shell.writeShortcutLink(lnk, "create", {
      target: launcher, cwd: packageRoot, icon, iconIndex: 0, description: "Eidolon-SC",
    })) return

    fs.mkdirSync(markerDir, { recursive: true })
    fs.writeFileSync(marker, new Date().toISOString(), "utf8")
  } catch {
    /* 建不了就算了，不影响使用 */
  }
}

module.exports = { ensureShortcut }
