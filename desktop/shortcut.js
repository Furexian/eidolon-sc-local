"use strict"

// 每次启动都看一眼桌面上的快捷方式：
// 没有就建一个；有但指向别处（比如整个文件夹搬了家）就改回当前这个包。
// 不再用「建过就不再检查」的标记文件。

const fs = require("node:fs")
const path = require("node:path")
const { app, shell } = require("electron")

function desktopPath() {
  try {
    return app.getPath("desktop")
  } catch {
    return path.join(process.env.USERPROFILE || "", "Desktop")
  }
}

function samePath(a, b) {
  if (!a || !b) return false
  return path.resolve(a).toLowerCase() === path.resolve(b).toLowerCase()
}

function ensureShortcut(root) {
  try {
    const desktop = desktopPath()
    const packageRoot = path.resolve(root, "..")
    // 有静默启动的 vbs 就用它：双击不会弹命令窗口。
    const launcher = [path.join(packageRoot, "启动游戏.vbs"), path.join(packageRoot, "启动游戏.bat")]
      .find((candidate) => fs.existsSync(candidate))
    if (!fs.existsSync(desktop) || !launcher) return

    const themeIcon = path.join(root, "app", "theme", "icon.ico")
    const icon = fs.existsSync(themeIcon) ? themeIcon : path.join(__dirname, "icon.ico")
    const lnk = path.join(desktop, "Eidolon-SC.lnk")
    const wanted = {
      target: launcher,
      cwd: packageRoot,
      icon,
      iconIndex: 0,
      description: "Eidolon-SC",
    }

    // 只认本包的启动器：目标文件名得是 启动游戏.vbs / local-launcher.bat / 启动游戏.bat。
    // 指向别的程序（比如另一个 Eidolon-SC 版本的快捷方式）时不动它。
    const ours = (target) => {
      const base = String(target || "").split(/[\\/]/).pop().toLowerCase()
      return base === "启动游戏.vbs" || base === "local-launcher.bat" || base === "启动游戏.bat"
    }

    let existing = null
    try {
      existing = shell.readShortcutLink(lnk)
    } catch {
      existing = null
    }
    if (!existing) {
      shell.writeShortcutLink(lnk, "create", wanted)
      return
    }
    if (!ours(existing.target)) return
    // 搬家之后目标、工作目录、图标都会变；只要有一处对不上就改回来。
    if (
      !samePath(existing.target, wanted.target) ||
      !samePath(existing.cwd, wanted.cwd) ||
      !samePath(String(existing.icon || "").split(",")[0], icon)
    ) {
      shell.writeShortcutLink(lnk, "replace", wanted)
    }
  } catch {
    /* 建不了就算了，不影响使用 */
  }
}

module.exports = { ensureShortcut }
