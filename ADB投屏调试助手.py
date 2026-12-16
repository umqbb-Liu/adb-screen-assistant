# -*- coding: utf-8 -*-
"""
ADB 投屏调试助手（Windows）
功能：一键启动 ADB 服务 / 设备管理（USB + 网络）/ scrcpy 投屏 /
      交互式 ADB Shell 终端（命令历史、Ctrl+C）/ 截图、装 APK、文件推拉、logcat 等快捷操作。
中性调试工具，不绑定任何公司 / 个人信息。
"""

import os
import sys
import json
import glob
import time
import queue
import shlex
import posixpath
import re
import xml.etree.ElementTree as ET
import shutil
import threading
import subprocess
import tempfile
import datetime
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from tkinter import font as tkfont
import math
import webbrowser


# 后台线程在窗口关闭/主循环退出后调用 after 时，Tk 会抛 TclError/RuntimeError，
# 这里统一静默丢弃，避免关闭窗口瞬间控制台打印线程异常。
_orig_tk_after = tk.Misc.after


def _safe_tk_after(self, ms, func=None, *args):
    try:
        return _orig_tk_after(self, ms, func, *args)
    except (tk.TclError, RuntimeError):
        return None


tk.Misc.after = _safe_tk_after


# ----------------------------------------------------------------------------
# 圆角立体按钮（Canvas 自绘：纵向渐变 + 顶部高光 + 圆角描边 + 按下凹陷）
# 全局替换 ttk.Button，接口兼容 text/command/style/width/state/configure。
# ----------------------------------------------------------------------------
def _hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _rgb_hex(r, g, b):
    return "#%02x%02x%02x" % (max(0, min(255, int(r))),
                             max(0, min(255, int(g))),
                             max(0, min(255, int(b))))


def _mix(c1, c2, t):
    a, b = _hex_rgb(c1), _hex_rgb(c2)
    return _rgb_hex(a[0] + (b[0] - a[0]) * t,
                    a[1] + (b[1] - a[1]) * t,
                    a[2] + (b[2] - a[2]) * t)


def _round_points(x1, y1, x2, y2, r, steps=8):
    r = min(r, (x2 - x1) / 2, (y2 - y1) / 2)
    pts = []
    for cx, cy, a0, a1 in ((x2 - r, y1 + r, -90, 0),
                          (x2 - r, y2 - r, 0, 90),
                          (x1 + r, y2 - r, 90, 180),
                          (x1 + r, y1 + r, 180, 270)):
        for i in range(steps + 1):
            a = math.radians(a0 + (a1 - a0) * i / steps)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


class RoundedButton(tk.Canvas):
    _FONT = ("Microsoft YaHei UI", 10, "bold")

    def __init__(self, master=None, text="", command=None, style=None,
                 width=None, height=36, radius=9, **kw):
        parent_bg = self._resolve_bg(master)
        super().__init__(master, highlightthickness=0, bd=0, bg=parent_bg)
        self._text = text
        self._command = command
        self._style = style or ""
        self._width_chars = width
        self._bh = height
        self._r = radius
        self._enabled = True
        self._hover = False
        self._pressed = False
        self._font = tkfont.Font(font=self._FONT)
        self._bw = self._calc_w()
        super().configure(width=self._bw, height=self._bh)
        self.bind("<Configure>", self._on_configure)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<space>", self._on_key)
        self.bind("<Return>", self._on_key)
        self._draw()

    @staticmethod
    def _resolve_bg(master):
        try:
            bg = master.cget("background")
            if bg:
                return bg
        except Exception:
            pass
        return "#dde5ee"

    def _calc_w(self):
        text_w = self._font.measure(self._text or "")
        if self._width_chars:
            try:
                char_w = int(self._font.measure("0") * int(self._width_chars))
                return max(64, text_w + 32, char_w + 32)
            except Exception:
                pass
        return max(60, text_w + 32)

    def _palette(self):
        accent = "Accent" in (self._style or "")
        if not self._enabled:
            if accent:
                return ("#c7d5ea", "#b9c9e2", "#a9bbd8", "#ffffff")
            return ("#f3f6fa", "#dde5ee", "#dbe3ee", "#9aa8ba")
        if self._pressed:
            if accent:
                return ("#2b63c8", "#2354b4", "#1e4aa0", "#ffffff")
            return ("#dce6f2", "#cfdcee", "#b9cbe2", "#1e293b")
        if self._hover:
            if accent:
                return ("#5d95f6", "#3b79e9", "#2f6fe0", "#ffffff")
            return ("#ffffff", "#dce9fb", "#8fb0e0", "#16305c")
        if accent:
            return ("#4b87f1", "#2f6fe0", "#2a62c6", "#ffffff")
        return ("#ffffff", "#e7eef8", "#bcc9da", "#1e293b")

    def _draw(self):
        self.delete("all")
        w = self.winfo_width()
        if w <= 1:
            w = self._bw
        h = self._bh
        top, bottom, border, fg = self._palette()
        r = min(self._r, h / 2, w / 2)
        # 纵向渐变（按圆角逐行裁剪）
        for y in range(h):
            if y < r:
                dy = r - y
                inset = r - int(math.sqrt(max(0.0, r * r - dy * dy)))
            elif y > h - r:
                dy = y - (h - r)
                inset = r - int(math.sqrt(max(0.0, r * r - dy * dy)))
            else:
                inset = 0
            color = _mix(top, bottom, y / max(1, h - 1))
            self.create_line(inset, y, w - inset - 1, y, fill=color)
        # 圆角描边
        self.create_polygon(_round_points(0.5, 0.5, w - 0.5, h - 0.5, r),
                            fill="", outline=border, width=1)
        # 顶部高光线
        if not self._pressed:
            hl = _mix(top, "#ffffff", 0.55)
            self.create_line(r + 1, 1, w - r - 2, 1, fill=hl)
        # 文字（按下时下移 1px）
        ty = h / 2 + (1 if self._pressed else 0)
        self.create_text(w / 2, ty, text=self._text, fill=fg, font=self._FONT)

    def _on_configure(self, event):
        if event.width != self._bw or event.height != self._bh:
            self._bw = event.width
            self._draw()

    def _on_enter(self, _e):
        if self._enabled:
            self._hover = True
            self._draw()

    def _on_leave(self, _e):
        self._hover = False
        self._pressed = False
        self._draw()

    def _on_press(self, _e):
        if self._enabled:
            self._pressed = True
            self._draw()

    def _on_release(self, event):
        if not self._enabled:
            return
        was_pressed = self._pressed
        self._pressed = False
        self._draw()
        if was_pressed and self._command:
            x, y = event.x, event.y
            if 0 <= x <= self.winfo_width() and 0 <= y <= self.winfo_height():
                self._command()

    def _on_key(self, _e):
        if self._enabled and self._command:
            self._pressed = True
            self._draw()
            self.after(90, lambda: (self._draw(), self._command()))

    # ---- ttk.Button 兼容接口 ----
    def configure(self, cnf=None, **kw):
        if cnf is None:
            cnf = {}
        cnf = dict(cnf)
        cnf.update(kw)
        changed = False
        if "text" in cnf:
            self._text = str(cnf["text"])
            self._bw = self._calc_w()
            changed = True
        if "command" in cnf:
            self._command = cnf["command"]
        if "style" in cnf:
            self._style = cnf["style"] or ""
            changed = True
        if "width" in cnf:
            self._width_chars = cnf["width"]
            self._bw = self._calc_w()
            changed = True
        if "state" in cnf:
            st = cnf["state"]
            if isinstance(st, str):
                self._enabled = st != "disabled"
            else:
                self._enabled = "disabled" not in list(st)
            changed = True
        if changed:
            super().configure(width=self._bw, height=self._bh)
            self._draw()

    config = configure

    def cget(self, key):
        if key == "text":
            return self._text
        if key == "command":
            return self._command
        if key == "style":
            return self._style
        if key == "state":
            return "normal" if self._enabled else "disabled"
        if key == "width":
            return self._width_chars
        return super().cget(key)

    def state(self, statespec=None):
        if statespec is None:
            return ("!disabled",) if self._enabled else ("disabled",)
        if isinstance(statespec, str):
            statespec = statespec.split()
        if "disabled" in statespec:
            self._enabled = False
        if "!disabled" in statespec:
            self._enabled = True
        self._draw()
        return ()

    def instate(self, statespec, callback=None):
        if isinstance(statespec, str):
            statespec = statespec.split()
        ok = ("disabled" in statespec) == (not self._enabled)
        if callback is not None and ok:
            callback()
        return ok


# 全局替换：之后所有 ttk.Button(...) 均为圆角立体按钮
ttk.Button = RoundedButton

# ----------------------------------------------------------------------------
# 常量与路径
# ----------------------------------------------------------------------------
APP_NAME = "ADB投屏调试助手"
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW

if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))


def resource_path(rel):
    """打包后资源在 sys._MEIPASS；源码运行时在脚本目录。"""
    base = getattr(sys, "_MEIPASS", None) or APP_DIR
    return os.path.join(base, rel)

# 内置免安装组件：打包后位于解压目录 tools 下，源码运行时位于项目 tools 下
BUILTIN_ADB = resource_path(os.path.join("tools", "platform-tools", "adb.exe"))
BUILTIN_SCRCPY = resource_path(os.path.join("tools", "scrcpy", "scrcpy.exe"))

CONFIG_PATH = os.path.join(APP_DIR, "config.json")
LOG_DIR = os.path.join(APP_DIR, "logs")
SHOT_DIR_DEFAULT = os.path.join(APP_DIR, "截图")
os.makedirs(SHOT_DIR_DEFAULT, exist_ok=True)


def ensure_log_dir():
    """仅在真正需要写日志时创建 logs 目录（默认不生成任何日志文件）。"""
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        return LOG_DIR
    except Exception:
        return ""


DEFAULT_CONFIG = {
    "adb_path": "",
    "scrcpy_path": "",
    "enable_log_file": False,
    "stay_awake": True,
    "turn_screen_off": False,
    "fullscreen": False,
    "always_on_top": False,
    "max_size": "原始",
    "bitrate": "8",
    "window_title": "ADB投屏",
    "extra_args": "",
    "auto_refresh": True,
    "screenshot_dir": "",
    "netcam_history": [],
    "netcam_save_dir": "",
    "netcam_transport": "自动识别",
    "netcam_devices": [],
}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def find_adb(cfg):
    """优先使用软件内置 adb；其次旧配置、PATH、常见安装位置、scrcpy 同目录。"""
    candidates = []
    if os.path.isfile(BUILTIN_ADB):
        candidates.append(BUILTIN_ADB)
    if cfg.get("adb_path"):
        candidates.append(cfg["adb_path"])
    found = shutil.which("adb")
    if found:
        candidates.append(found)
    candidates += [
        r"D:\Android\sdk\platform-tools\adb.exe",
        r"C:\Android\sdk\platform-tools\adb.exe",
        r"C:\Users\%s\AppData\Local\Android\Sdk\platform-tools\adb.exe" % os.environ.get("USERNAME", ""),
    ]
    candidates += glob.glob(r"D:\Program Files (x86)\scrcpy-win64-*\adb.exe")
    candidates += glob.glob(r"C:\Program Files\scrcpy-win64-*\adb.exe")
    for p in candidates:
        if p and os.path.isfile(p):
            return os.path.normpath(p)
    return ""


def find_scrcpy(cfg):
    candidates = []
    if os.path.isfile(BUILTIN_SCRCPY):
        candidates.append(BUILTIN_SCRCPY)
    if cfg.get("scrcpy_path"):
        candidates.append(cfg["scrcpy_path"])
    found = shutil.which("scrcpy")
    if found:
        candidates.append(found)
    candidates += glob.glob(r"D:\Program Files (x86)\scrcpy-win64-*\scrcpy.exe")
    candidates += glob.glob(r"C:\Program Files\scrcpy-win64-*\scrcpy.exe")
    candidates += glob.glob(r"C:\Program Files (x86)\scrcpy-win64-*\scrcpy.exe")
    for p in candidates:
        if p and os.path.isfile(p):
            return os.path.normpath(p)
    return ""


def run_cmd(cmd, timeout=20, binary=False, env=None):
    """执行命令，返回 (returncode, stdout_text_or_bytes, stderr_text)。"""
    try:
        p = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout,
            creationflags=NO_WINDOW,
            env=env,
        )
        if binary:
            return p.returncode, p.stdout, p.stderr.decode("utf-8", "replace")
        return (
            p.returncode,
            p.stdout.decode("utf-8", "replace"),
            p.stderr.decode("utf-8", "replace"),
        )
    except subprocess.TimeoutExpired:
        return -1, "", "命令执行超时（%ss）" % timeout
    except FileNotFoundError:
        return -2, "", "找不到程序：%s" % cmd[0]
    except Exception as e:
        return -3, "", str(e)


# ----------------------------------------------------------------------------
# 交互式 ADB Shell 会话（后台读线程）
# ----------------------------------------------------------------------------
class ShellSession:
    def __init__(self, adb_path, serial, out_queue):
        self.adb = adb_path
        self.serial = serial
        self.q = out_queue
        self.alive = False
        self.proc = None
        cmd = [adb_path]
        if serial:
            cmd += ["-s", serial]
        # 关闭远端回显：命令由本软件统一着色显示，避免“输入一次、屏幕显示两遍”
        cmd += ["shell", "stty -echo 2>/dev/null; exec sh"]
        try:
            self.proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
                creationflags=NO_WINDOW,
            )
            self.alive = True
            threading.Thread(target=self._reader, daemon=True).start()
        except Exception as e:
            self.q.put(("log", "启动 Shell 失败：%s" % e, "err"))

    def _reader(self):
        try:
            while True:
                chunk = self.proc.stdout.read(4096)
                if not chunk:
                    break
                self.q.put(("out", chunk.decode("utf-8", "replace")))
        except Exception:
            pass
        finally:
            self.alive = False
            self.q.put(("shell_exit", None))

    def send(self, text):
        if not self.alive or not self.proc or not self.proc.stdin:
            return False
        try:
            self.proc.stdin.write(text.encode("utf-8"))
            self.proc.stdin.flush()
            return True
        except Exception:
            self.alive = False
            return False

    def interrupt(self):
        return self.send("\x03")

    def close(self):
        self.alive = False
        if self.proc:
            try:
                self.proc.terminate()
            except Exception:
                pass


# ----------------------------------------------------------------------------
# 安卓文件管理器（浏览根目录 / 拉取 / 推送）
# ----------------------------------------------------------------------------
class RemoteDirPicker(tk.Toplevel):
    """设备端目录选择器：只列文件夹，双击进入，确定返回目录路径。"""

    def __init__(self, master, adb_path, serial, start="/sdcard",
                 title="选择设备目录"):
        super().__init__(master)
        self.title(title)
        self.geometry("580x480")
        self.minsize(480, 380)
        self.configure(bg="#dde5ee")
        self.adb = adb_path
        self.serial = serial
        self.path = start or "/sdcard"
        self.result = None
        self._loading = False
        self.entry_map = {}

        top = ttk.Frame(self, padding=(8, 8, 8, 4))
        top.pack(fill="x")
        ttk.Label(top, text="目录：").pack(side="left")
        self.path_var = tk.StringVar(value=self.path)
        ent = ttk.Entry(top, textvariable=self.path_var)
        ent.pack(side="left", fill="x", expand=True, padx=4)
        ent.bind("<Return>", lambda e: self.load())
        ttk.Button(top, text="转到", command=self.load).pack(side="left")
        ttk.Button(top, text="上级", command=self.go_up).pack(side="left", padx=(4, 0))
        ttk.Button(top, text="刷新", command=self.load).pack(side="left", padx=(4, 0))

        mid = ttk.Frame(self, padding=(8, 4))
        mid.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(mid, columns=("name", "date"),
                                 show="headings", selectmode="browse")
        self.tree.heading("name", text="文件夹")
        self.tree.heading("date", text="修改时间")
        self.tree.column("name", width=380, anchor="w")
        self.tree.column("date", width=150, anchor="center")
        vsb = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", lambda e: self.enter_selected())

        bot = ttk.Frame(self, padding=(8, 4, 8, 8))
        bot.pack(fill="x")
        self.tip_var = tk.StringVar(value="双击文件夹进入；点“选择当前目录”确认。")
        ttk.Label(bot, textvariable=self.tip_var,
                  foreground="#64748b").pack(side="left")
        ttk.Button(bot, text="选择当前目录",
                   command=self.choose_current).pack(side="right")
        ttk.Button(bot, text="取消", command=self.destroy).pack(side="right", padx=6)

        self.transient(master)
        self.grab_set()
        self.load()

    def load(self):
        if self._loading:
            return
        path = self.path_var.get().strip() or "/"
        self._loading = True
        self.tip_var.set("读取中…")
        threading.Thread(target=self._worker, args=(path,), daemon=True).start()

    def _worker(self, path):
        qpath = shlex.quote(path.rstrip("/") + "/")
        rc, out, err = run_cmd(
            [self.adb, "-s", self.serial, "shell",
             "ls -la " + qpath], timeout=20)
        dirs = []
        if rc == 0:
            for line in (out or "").splitlines():
                if not line or line.startswith("total "):
                    continue
                p = line.split(None, 7)
                if len(p) < 8:
                    continue
                perm, name = p[0], p[7]
                if name in (".", ".."):
                    continue
                if perm.startswith("d") or perm.startswith("l"):
                    target = ""
                    if " -> " in name:
                        name, target = name.split(" -> ", 1)
                        name, target = name.strip(), target.strip()
                    dirs.append((name, p[5] + " " + p[6], target))
        dirs.sort(key=lambda x: x[0].lower())
        self.after(0, self._fill, path, dirs, (err or "").strip())

    def _fill(self, path, dirs, error):
        self._loading = False
        self.path = path
        self.path_var.set(path)
        self.tree.delete(*self.tree.get_children())
        self.entry_map = {}
        for name, date, target in dirs:
            self.tree.insert("", "end", values=(name, date))
            self.entry_map[name] = target
        if error:
            self.tip_var.set("读取失败（可能无权限）：%s" % error[-80:])
        else:
            self.tip_var.set("共 %d 个文件夹；双击进入，或直接选择当前目录。" % len(dirs))

    def enter_selected(self):
        sel = self.tree.selection()
        if not sel:
            return
        name = self.tree.item(sel[0], "values")[0]
        target = self.entry_map.get(name, "")
        if target.startswith("/"):
            new = posixpath.normpath(target)
        elif target:
            new = posixpath.normpath(posixpath.join(self.path, target))
        else:
            new = posixpath.normpath(posixpath.join(self.path, name))
        self.path_var.set(new)
        self.load()

    def go_up(self):
        if self.path == "/":
            return
        self.path_var.set(posixpath.dirname(self.path.rstrip("/")) or "/")
        self.load()

    def choose_current(self):
        self.result = self.path
        self.destroy()


class FileManager(tk.Toplevel):
    def __init__(self, master, adb_path, serial, start_path="/"):
        super().__init__(master)
        self.title("安卓文件管理器 - %s" % serial)
        self.geometry("960x620")
        self.minsize(760, 460)
        self.configure(bg="#dde5ee")
        self.adb = adb_path
        self.serial = serial
        self.path = start_path
        self._loading = False
        self._busy = False
        self._last_local = ""
        self.entry_map = {}
        self._action_buttons = []

        top = ttk.Frame(self, padding=(8, 8, 8, 4))
        top.pack(fill="x")
        ttk.Label(top, text="路径：").pack(side="left")
        self.path_var = tk.StringVar(value=start_path)
        self.path_entry = ttk.Entry(top, textvariable=self.path_var)
        self.path_entry.pack(side="left", fill="x", expand=True, padx=4)
        self.path_entry.bind("<Return>", lambda e: self.load())
        ttk.Button(top, text="转到", command=self.load).pack(side="left")
        ttk.Button(top, text="上级", command=self.go_up).pack(side="left", padx=(4, 0))
        ttk.Button(top, text="刷新", command=self.load).pack(side="left", padx=(4, 0))

        mid = ttk.Frame(self, padding=(8, 4))
        mid.pack(fill="both", expand=True)
        cols = ("name", "size", "type", "date")
        self.tree = ttk.Treeview(mid, columns=cols, show="headings", selectmode="extended")
        self.tree.heading("name", text="名称")
        self.tree.heading("size", text="大小")
        self.tree.heading("type", text="类型")
        self.tree.heading("date", text="修改时间")
        self.tree.column("name", width=340, anchor="w")
        self.tree.column("size", width=100, anchor="e")
        self.tree.column("type", width=80, anchor="center")
        self.tree.column("date", width=150, anchor="center")
        vsb = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", self.on_double)

        bot = ttk.Frame(self, padding=(8, 4, 8, 8))
        bot.pack(fill="x")
        r1 = ttk.Frame(bot)
        r1.pack(fill="x")
        self.btn_pull = ttk.Button(r1, text="拉取选中到电脑（可多选）",
                                    command=self.pull_selected)
        self.btn_pull.pack(side="left")
        self.btn_push_file = ttk.Button(r1, text="推送文件到当前目录",
                                        command=self.push_files)
        self.btn_push_file.pack(side="left", padx=6)
        self.btn_push_dir = ttk.Button(r1, text="推送文件夹到当前目录",
                                       command=self.push_folder)
        self.btn_push_dir.pack(side="left")
        self.btn_push_pick = ttk.Button(r1, text="推送到指定目录…",
                                        command=self.push_to_other)
        self.btn_push_pick.pack(side="left", padx=6)
        self.status_var = tk.StringVar(value="准备读取…")
        ttk.Label(r1, textvariable=self.status_var,
                  style="Status.TLabel").pack(side="right")

        r2 = ttk.Frame(bot)
        r2.pack(fill="x", pady=(6, 0))
        self.btn_copy = ttk.Button(r2, text="复制到…（设备内）", command=self.copy_to)
        self.btn_copy.pack(side="left")
        self.btn_move = ttk.Button(r2, text="移动到…（设备内）", command=self.move_to)
        self.btn_move.pack(side="left", padx=6)
        self.btn_mkdir = ttk.Button(r2, text="新建文件夹", command=self.mkdir)
        self.btn_mkdir.pack(side="left")
        self.btn_open_local = ttk.Button(r2, text="打开电脑保存目录",
                                         command=self.open_local)
        self.btn_open_local.pack(side="left", padx=6)
        ttk.Label(r2, text="提示：按住 Ctrl/Shift 可多选；双击文件夹进入。",
                  foreground="#64748b").pack(side="left", padx=8)

        self._action_buttons = [self.btn_pull, self.btn_push_file, self.btn_push_dir,
                                self.btn_push_pick, self.btn_copy, self.btn_move,
                                self.btn_mkdir]
        self.load()

    def load(self):
        if self._loading:
            return
        path = self.path_var.get().strip() or "/"
        self._loading = True
        self.status_var.set("读取中…")
        threading.Thread(target=self._load_worker, args=(path,), daemon=True).start()

    def _load_worker(self, path):
        # 尾斜杠确保 /sdcard 这类符号链接目录列出内容，而不是链接本身
        qpath = shlex.quote(path.rstrip("/") + "/")
        cmd = "ls -la " + qpath
        rc, out, err = run_cmd([self.adb, "-s", self.serial, "shell", cmd], timeout=20)
        items = []
        error = ""
        if rc == 0:
            for line in out.splitlines():
                if not line or line.startswith("total "):
                    continue
                # 真机为 8 列：权限 链接数 属主 属组 大小 日期 时间 名称
                parts = line.split(None, 7)
                if len(parts) < 8:
                    continue
                perm = parts[0]
                size = parts[4]
                date = parts[5] + " " + parts[6]
                name = parts[7]
                is_dir = perm.startswith("d")
                is_link = perm.startswith("l")
                target = ""
                if is_link and " -> " in name:
                    name, target = name.split(" -> ", 1)
                    name = name.strip()
                    target = target.strip()
                if is_dir:
                    ftype = "目录"
                elif is_link:
                    ftype = "链接"
                else:
                    ftype = "文件"
                items.append((name, "" if is_dir else size, ftype, date,
                              is_dir, is_link, target))
        else:
            error = (err or out).strip()
        # 目录 -> 链接 -> 文件，同类按名称排序
        rank = {"目录": 0, "链接": 1, "文件": 2}
        items.sort(key=lambda x: (rank.get(x[2], 3), x[0].lower()))
        self.after(0, self._fill, path, items, error)

    def _fill(self, path, items, error):
        self._loading = False
        self.path = path
        self.path_var.set(path)
        self.tree.delete(*self.tree.get_children())
        self.entry_map = {}
        for name, size, ftype, date, is_dir, is_link, target in items:
            self.tree.insert("", "end", values=(name, size, ftype, date))
            self.entry_map[name] = {"is_dir": is_dir, "is_link": is_link, "target": target}
        if error:
            self.status_var.set("无法读取（可能无权限）：%s" % error[-90:])
        else:
            self.status_var.set("%d 项；双击目录/链接进入" % len(items))

    def on_double(self, event=None):
        sel = self.tree.selection()
        if not sel:
            return
        name, _size, ftype, _date = self.tree.item(sel[0], "values")
        info = self.entry_map.get(name, {})
        if ftype == "目录":
            self.enter(name)
        elif ftype == "链接":
            target = info.get("target") or ""
            if target:
                if target.startswith("/"):
                    new = posixpath.normpath(target)
                else:
                    new = posixpath.normpath(posixpath.join(self.path, target))
                self.path_var.set(new)
                self.load()
            else:
                self.enter(name)
        elif ftype == "文件":
            remote = self._remote_path(name)
            if self._is_text_file(name):
                TextEditor(self, self.adb, self.serial, remote, name)
            else:
                messagebox.showinfo(
                    "提示",
                    "这是二进制/非文本文件，不能直接编辑。\n"
                    "可选中后点“拉取选中项到电脑”，用电脑上的软件打开。",
                    parent=self)

    TEXT_EXTS = {
        ".txt", ".conf", ".config", ".ini", ".cfg", ".sh", ".bash", ".rc",
        ".xml", ".json", ".yaml", ".yml", ".properties", ".prop", ".log",
        ".md", ".py", ".java", ".c", ".h", ".cpp", ".cc", ".js", ".ts",
        ".html", ".htm", ".css", ".csv", ".list", ".env", ".service",
        ".mk", ".gradle", ".toml", ".lua", ".go", ".rs", ".php", ".sql",
    }
    TEXT_NAMES = {"readme", "makefile", "dockerfile", "hosts", "fstab"}

    @classmethod
    def _is_text_file(cls, name):
        low = name.lower()
        if low in cls.TEXT_NAMES:
            return True
        return posixpath.splitext(low)[1] in cls.TEXT_EXTS

    def enter(self, name):
        new = posixpath.normpath(posixpath.join(self.path, name))
        self.path_var.set(new)
        self.load()

    def go_up(self):
        if self.path == "/":
            return
        parent = posixpath.dirname(self.path.rstrip("/")) or "/"
        self.path_var.set(parent)
        self.load()

    def _selected_names(self):
        return [self.tree.item(i, "values")[0] for i in self.tree.selection()]

    def _remote_path(self, name):
        if self.path == "/":
            return "/" + name
        return self.path.rstrip("/") + "/" + name

    def _set_busy(self, busy):
        self._busy = busy
        state = "disabled" if busy else "normal"
        for b in self._action_buttons:
            try:
                b.configure(state=state)
            except tk.TclError:
                pass

    # ---------------- 拉取到电脑（支持多选文件/文件夹） ----------------
    def pull_selected(self):
        names = self._selected_names()
        if not names:
            messagebox.showinfo("提示", "请先选中一个或多个文件/文件夹（Ctrl/Shift 多选）。",
                                parent=self)
            return
        local = filedialog.askdirectory(title="选择保存到的本地文件夹", parent=self)
        if not local:
            return
        self._last_local = local
        self._set_busy(True)
        self.status_var.set("正在拉取 %d 项到 %s …" % (len(names), local))
        threading.Thread(target=self._pull_multi_worker,
                         args=(names, local), daemon=True).start()

    def _pull_multi_worker(self, names, local):
        ok = 0
        for name in names:
            remote = self._remote_path(name)
            self.after(0, lambda n=name: self.status_var.set("拉取中：%s" % n))
            rc, out, err = run_cmd(
                [self.adb, "-s", self.serial, "pull", remote, local], timeout=1800)
            if rc == 0:
                ok += 1
            else:
                text = (out + err).strip()
                self.after(0, lambda n=name, t=text:
                           self.status_var.set("拉取失败 %s：%s" % (n, t[-100:])))
        self.after(0, lambda: self._pull_done(ok, len(names), local))

    def _pull_done(self, ok, total, local):
        self._set_busy(False)
        self.status_var.set("拉取完成 %d/%d，保存于：%s" % (ok, total, local))
        if ok == total:
            if messagebox.askyesno(
                    "拉取完成", "成功拉取 %d 项。\n保存目录：%s\n\n是否立即打开该目录？"
                    % (ok, local), parent=self):
                try:
                    os.startfile(local)
                except Exception:
                    pass
        else:
            messagebox.showerror(
                "部分拉取失败", "成功 %d/%d。\n失败项可能是无权限或路径异常，"
                "可在状态条查看原因。" % (ok, total), parent=self)

    # ---------------- 推送到设备 ----------------
    def _push_dest(self):
        return self.path.rstrip("/") + "/"

    def push_files(self):
        files = filedialog.askopenfilenames(
            title="选择要推送到当前目录的文件（可多选）", parent=self)
        if not files:
            return
        self._start_push(list(files), self._push_dest())

    def push_folder(self):
        folder = filedialog.askdirectory(
            title="选择要整体推送的文件夹", parent=self)
        if not folder:
            return
        self._start_push([folder], self._push_dest())

    def push_to_other(self):
        choice = messagebox.askyesnocancel(
            "选择推送内容",
            "“是”：选择一个或多个文件\n“否”：选择整个文件夹\n“取消”：放弃",
            parent=self)
        if choice is None:
            return
        if choice:
            locals_ = list(filedialog.askopenfilenames(
                title="选择要推送的文件（可多选）", parent=self))
        else:
            folder = filedialog.askdirectory(title="选择要推送的文件夹", parent=self)
            locals_ = [folder] if folder else []
        if not locals_:
            return
        picker = RemoteDirPicker(self, self.adb, self.serial,
                                 start=self.path, title="选择推送目标目录")
        self.wait_window(picker)
        dest = picker.result
        if not dest:
            return
        self._start_push(locals_, dest.rstrip("/") + "/")

    def _start_push(self, locals_, dest):
        self._set_busy(True)
        self.status_var.set("正在推送 %d 项到 %s …" % (len(locals_), dest))
        threading.Thread(target=self._push_multi_worker,
                         args=(locals_, dest), daemon=True).start()

    def _push_multi_worker(self, locals_, dest):
        ok = 0
        failed = []
        for local in locals_:
            name = os.path.basename(local.rstrip("/\\"))
            self.after(0, lambda n=name: self.status_var.set("推送中：%s" % n))
            rc, out, err = run_cmd(
                [self.adb, "-s", self.serial, "push", local, dest], timeout=1800)
            if rc == 0:
                ok += 1
            else:
                failed.append(name)
                text = (out + err).strip()
                self.after(0, lambda n=name, t=text:
                           self.status_var.set("推送失败 %s：%s" % (n, t[-100:])))
        self.after(0, lambda: self._push_done(ok, len(locals_), failed, dest))

    def _push_done(self, ok, total, failed, dest):
        self._set_busy(False)
        self.load()
        if ok == total:
            self.status_var.set("推送完成 %d 项 → %s" % (ok, dest))
        else:
            self.status_var.set("推送完成 %d/%d，失败：%s"
                                % (ok, total, "、".join(failed[:5])))
            messagebox.showerror("部分推送失败",
                                 "成功 %d/%d。\n失败：%s"
                                 % (ok, total, "、".join(failed[:8])), parent=self)

    # ---------------- 设备内复制 / 移动 / 新建 ----------------
    def copy_to(self):
        self._copy_move("cp")

    def move_to(self):
        self._copy_move("mv")

    def _copy_move(self, op):
        names = self._selected_names()
        if not names:
            messagebox.showinfo("提示", "请先选中要复制/移动的文件或文件夹。", parent=self)
            return
        picker = RemoteDirPicker(self, self.adb, self.serial, start=self.path,
                                 title="选择%s目标目录" % ("复制" if op == "cp" else "移动"))
        self.wait_window(picker)
        dest = picker.result
        if not dest:
            return
        srcs = []
        for name in names:
            src = self._remote_path(name)
            if dest == src or dest.startswith(src.rstrip("/") + "/"):
                messagebox.showerror(
                    "无法操作", "目标目录不能是源本身或其子目录：\n%s" % src, parent=self)
                return
            srcs.append(src)
        self._set_busy(True)
        self.status_var.set("%s中…" % ("复制" if op == "cp" else "移动"))
        threading.Thread(target=self._copy_move_worker,
                         args=(op, srcs, dest), daemon=True).start()

    def _copy_move_worker(self, op, srcs, dest):
        ok = 0
        for src in srcs:
            if op == "cp":
                cmd = "cp -r %s %s/" % (shlex.quote(src), shlex.quote(dest))
            else:
                cmd = "mv %s %s/" % (shlex.quote(src), shlex.quote(dest))
            rc, out, err = run_cmd(
                [self.adb, "-s", self.serial, "shell", cmd], timeout=600)
            if rc == 0:
                ok += 1
            else:
                text = (out + err).strip()
                self.after(0, lambda s=src, t=text:
                           self.status_var.set("操作失败 %s：%s" % (s, t[-100:])))
        self.after(0, lambda: self._copy_move_done(ok, len(srcs), op))

    def _copy_move_done(self, ok, total, op):
        self._set_busy(False)
        self.load()
        self.status_var.set("%s完成 %d/%d" % ("复制" if op == "cp" else "移动", ok, total))

    def mkdir(self):
        name = simpledialog.askstring("新建文件夹", "文件夹名称：", parent=self)
        if not name or not name.strip():
            return
        name = name.strip()
        remote = self._remote_path(name)
        rc, out, err = run_cmd(
            [self.adb, "-s", self.serial, "shell",
             "mkdir -p " + shlex.quote(remote)], timeout=20)
        if rc == 0:
            self.load()
        else:
            messagebox.showerror("新建失败", (err or out).strip()[-200:], parent=self)

    def open_local(self):
        if self._last_local and os.path.isdir(self._last_local):
            try:
                os.startfile(self._last_local)
                return
            except Exception:
                pass
        messagebox.showinfo("提示", "还没有拉取过文件。\n先选中文件/文件夹，点“拉取选中到电脑”。",
                            parent=self)


# ----------------------------------------------------------------------------
# 文本文件编辑器（直接读取 / 写回主板，exec-out 保证换行不被转换）
# ----------------------------------------------------------------------------
class TextEditor(tk.Toplevel):
    def __init__(self, master, adb_path, serial, remote_path, name):
        super().__init__(master)
        self.fm = master
        self.adb = adb_path
        self.serial = serial
        self.remote = remote_path
        self.name = name
        self.title("编辑 - %s" % name)
        self.geometry("840x600")
        self.minsize(560, 420)
        self.configure(bg="#dde5ee")
        self._loading = True

        top = ttk.Frame(self, padding=(8, 8, 8, 4))
        top.pack(fill="x")
        ttk.Label(top, text="远程路径：", font=("Microsoft YaHei UI", 9, "bold")).pack(side="left")
        ttk.Label(top, text=remote_path, foreground="#6b7a90").pack(side="left", fill="x", expand=True)
        self.status_var = tk.StringVar(value="读取中…")
        ttk.Label(top, textvariable=self.status_var, foreground="#1d4ed8").pack(side="right")

        mid = ttk.Frame(self, padding=(8, 0))
        mid.pack(fill="both", expand=True)
        self.editor = tk.Text(mid, wrap="none", font=("Consolas", 10),
                              relief="solid", borderwidth=1, undo=True,
                              bg="#ffffff", fg="#263247", insertbackground="#1d4ed8",
                              highlightthickness=1, highlightbackground="#c6d2e1")
        ys = ttk.Scrollbar(mid, orient="vertical", command=self.editor.yview)
        xs = ttk.Scrollbar(mid, orient="horizontal", command=self.editor.xview)
        self.editor.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self.editor.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        mid.rowconfigure(0, weight=1)
        mid.columnconfigure(0, weight=1)

        bot = ttk.Frame(self, padding=(8, 6))
        bot.pack(fill="x")
        ttk.Button(bot, text="保存到主板", command=self.save).pack(side="left")
        ttk.Button(bot, text="重新加载", command=self.load).pack(side="left", padx=6)
        ttk.Button(bot, text="关闭", command=self.destroy).pack(side="right")
        ttk.Label(bot, text="保存会直接覆盖主板文件；系统目录需 root。",
                  foreground="#6b7a90").pack(side="left", padx=10)

        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.load()

    def load(self):
        self._loading = True
        self.status_var.set("读取中…")

        def work():
            rc, out, err = run_cmd(
                [self.adb, "-s", self.serial, "exec-out", "cat", self.remote], timeout=30)
            if rc == 0:
                self.after(0, self._fill, out or "")
            else:
                self.after(0, self._load_fail, (err or out or "读取失败").strip())
        threading.Thread(target=work, daemon=True).start()

    def _fill(self, text):
        self.editor.delete("1.0", "end")
        self.editor.insert("1.0", text)
        self.editor.edit_reset()
        self._loading = False
        self.status_var.set("已加载 %d 字符；编辑后点“保存到主板”" % len(text))

    def _load_fail(self, msg):
        self._loading = False
        self.status_var.set("读取失败")
        messagebox.showerror(
            "无法读取文件",
            msg + "\n\n系统文件可能需要 root 权限，可在串口窗点“获取root”后重试。",
            parent=self)

    def save(self):
        if self._loading:
            return
        content = self.editor.get("1.0", "end-1c")
        self.status_var.set("保存中…")

        def work():
            try:
                p = subprocess.Popen(
                    [self.adb, "-s", self.serial, "exec-out", "sh", "-c",
                     "cat > " + shlex.quote(self.remote)],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, creationflags=NO_WINDOW)
                _out, err = p.communicate(content.encode("utf-8"), timeout=30)
                if p.returncode == 0:
                    self.after(0, self._save_ok)
                else:
                    msg = (err or b"").decode("utf-8", "replace").strip()
                    self.after(0, lambda: self._save_fail(msg))
            except Exception as e:
                self.after(0, lambda: self._save_fail(str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _save_ok(self):
        self.status_var.set("已保存到主板：%s" % self.remote)
        self.editor.edit_reset()
        try:
            self.fm.load()
        except Exception:
            pass
        messagebox.showinfo("保存成功", "文件已写回：\n%s" % self.remote, parent=self)

    def _save_fail(self, msg):
        self.status_var.set("保存失败")
        messagebox.showerror(
            "保存失败",
            (msg or "未知错误") + "\n\n若为只读/权限错误，请在串口窗点“获取root”后重试。",
            parent=self)


# ----------------------------------------------------------------------------
# 调试工具箱（外设 / 网络 / 相机 / 文件 / 串口，独立窗口，不挤占主界面）
# ----------------------------------------------------------------------------
class ToolboxWindow(tk.Toplevel):
    def __init__(self, master):
        super().__init__(master)
        self.app = master
        self.title("调试工具箱")
        self.geometry("940x500")
        self.minsize(780, 380)
        self.configure(bg="#dde5ee")

        canvas = tk.Canvas(self, highlightthickness=0, bg="#dde5ee")
        sb = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        inner.bind("<Configure>",
                  lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        def _wheel(e):
            canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")
        canvas.bind("<Enter>", lambda e: canvas.bind_all("<MouseWheel>", _wheel))
        canvas.bind("<Leave>", lambda e: canvas.unbind_all("<MouseWheel>"))

        inner.columnconfigure(0, weight=1)
        inner.columnconfigure(1, weight=1)
        inner.columnconfigure(2, weight=1)

        def col(c, title, items):
            f = ttk.Frame(inner, padding=10)
            f.grid(row=0, column=c, sticky="nsew")
            ttk.Label(f, text=title, font=("Microsoft YaHei UI", 10, "bold")).pack(
                anchor="w", pady=(0, 6))
            for text, key in items:
                ttk.Button(f, text=text,
                           command=lambda k=key: self.on_click(k)).pack(
                    fill="x", pady=3)

        col(0, "外设 / 存储 / 文件", [
            ("USB设备 / 集线器", "usb"),
            ("U盘 / 移动存储挂载", "storage"),
            ("USB串口节点查询", "serial"),
            ("串口调试终端（收发数据）", "serial_term"),
            ("文件管理器（浏览安卓根目录）", "files"),
            ("应用管理（卸载/预装）", "app_manager"),
        ])
        col(1, "网络", [
            ("网络 / 网关 / DNS", "net"),
            ("WiFi / 以太网", "wifi"),
            ("一键全面体检", "all"),
        ])
        col(2, "相机控制（配合投屏）", [
            ("📷 相机控制台（拍照/录像/切换）", "camera_window"),
            ("🌐 网络摄像头抓取（RTSP/HTTP）", "netcam"),
            ("摄像头信息（前/后）", "camera_info"),
            ("相机照片/视频拉取", "cam_pull"),
        ])

    def on_click(self, key):
        if key == "serial_term":
            self.app.open_serial_terminal()
        elif key == "camera_window":
            self.app.open_camera_window()
        elif key == "netcam":
            self.app.open_netcam_window()
        elif key == "app_manager":
            self.app.open_app_manager()
        else:
            self.app.peri_action(key)


# ----------------------------------------------------------------------------
# 串口调试终端（通过 adb 在主板上 stty + cat 读取，echo 写入）
# ----------------------------------------------------------------------------
class SerialWindow(tk.Toplevel):
    def __init__(self, master, adb_path, serial):
        super().__init__(master)
        self.app = master
        self.adb = adb_path
        self.serial = serial
        self.title("串口调试 - %s" % serial)
        self.configure(bg="#dde5ee")
        self.minsize(880, 520)
        try:
            sw0, sh0 = self.winfo_screenwidth(), self.winfo_screenheight()
            wl0, wt0, wr0, wb0 = self.app._work_area(sw0, sh0)
            aw0, ah0 = wr0 - wl0, wb0 - wt0
            w0 = min(1000, aw0 - 16)
            h0 = min(600, ah0 - 12)
            self.geometry("%dx%d+%d+%d" % (
                w0, h0, wl0 + max(0, (aw0 - w0) // 2), wt0 + 4))
        except Exception:
            self.geometry("1000x600")
        self.proc = None
        self.reader_thread = None
        self.q = queue.Queue()
        self.devices = []
        self.chunks = []          # (时间戳, 原始字节, "rx"/"tx")
        self.tx_history = []
        self.hist_idx = -1
        self.rx_bytes = 0
        self.tx_bytes = 0
        self.cycle_running = False
        self.cycle_timer = None
        self._next_due = {}
        self._preset_rows = []
        self.presets = list(self.app.cfg.get("serial_presets", []) or [])
        self._preset_save_timer = None

        # 顶部：连接参数（紧凑两行）
        top1 = ttk.Frame(self, padding=(10, 6, 10, 1))
        top1.pack(fill="x")
        ttk.Label(top1, text="节点").pack(side="left")
        self.dev_var = tk.StringVar()
        self.dev_combo = ttk.Combobox(top1, textvariable=self.dev_var, width=14, state="readonly")
        self.dev_combo.pack(side="left", padx=(3, 6))
        ttk.Button(top1, text="刷新", command=self.refresh_nodes).pack(side="left")
        ttk.Label(top1, text="波特率").pack(side="left", padx=(10, 3))
        self.baud_var = tk.StringVar(value="115200")
        ttk.Combobox(top1, textvariable=self.baud_var, width=7, state="readonly",
                     values=["9600", "19200", "38400", "57600", "115200",
                             "230400", "460800", "921600"]).pack(side="left")
        self.btn_open = ttk.Button(top1, text="打开串口", command=self.toggle_open)
        self.btn_open.pack(side="left", padx=10)
        ttk.Button(top1, text="获取root", command=self.try_root).pack(side="right")

        top2 = ttk.Frame(self, padding=(10, 1, 10, 4))
        top2.pack(fill="x")
        ttk.Label(top2, text="数据位").pack(side="left")
        self.data_bits_var = tk.StringVar(value="8")
        ttk.Combobox(top2, textvariable=self.data_bits_var, width=4, state="readonly",
                     values=["8", "7"]).pack(side="left", padx=(3, 10))
        ttk.Label(top2, text="校验").pack(side="left")
        self.parity_var = tk.StringVar(value="None")
        ttk.Combobox(top2, textvariable=self.parity_var, width=6, state="readonly",
                     values=["None", "Even", "Odd"]).pack(side="left", padx=(3, 10))
        ttk.Label(top2, text="停止位").pack(side="left")
        self.stop_bits_var = tk.StringVar(value="1")
        ttk.Combobox(top2, textvariable=self.stop_bits_var, width=4, state="readonly",
                     values=["1", "2"]).pack(side="left", padx=(3, 10))
        ttk.Label(top2, text="参数在“打开串口”时生效", foreground="#8a97a8").pack(side="left")

        # 底部状态栏（先 pack，固定在最下）
        statusbar = ttk.Frame(self, style="Bar.TFrame")
        statusbar.pack(side="bottom", fill="x")
        self.port_status_var = tk.StringVar(value="串口未打开")
        ttk.Label(statusbar, textvariable=self.port_status_var,
                  style="Status.TLabel", padding=(8, 3)).pack(side="left")
        self.tx_count_var = tk.StringVar(value="Tx: 0 字节")
        ttk.Label(statusbar, textvariable=self.tx_count_var,
                  style="Status.TLabel", padding=(8, 3)).pack(side="right")

        # 主体：左发送 / 右接收
        main = ttk.Frame(self, padding=(10, 2, 10, 4))
        main.pack(fill="both", expand=True)

        # ===== 左栏：发送（单条 + 多条循环/预设）=====
        left = ttk.Frame(main)
        left.pack(side="left", fill="y")
        nb = ttk.Notebook(left)
        nb.pack(fill="both", expand=True)

        # —— 单条发送页 ——
        tab_single = ttk.Frame(nb, padding=6)
        nb.add(tab_single, text="单条发送")
        opt = ttk.Frame(tab_single)
        opt.pack(fill="x")
        self.tx_mode = tk.StringVar(value="ASCII")
        ttk.Radiobutton(opt, text="ASCII", variable=self.tx_mode,
                        value="ASCII").pack(side="left")
        ttk.Radiobutton(opt, text="HEX", variable=self.tx_mode,
                        value="HEX").pack(side="left", padx=(6, 0))
        ttk.Label(opt, text="行尾").pack(side="left", padx=(10, 2))
        self.nl_var = tk.StringVar(value="CRLF")
        ttk.Combobox(opt, textvariable=self.nl_var, width=5, state="readonly",
                     values=["无", "CR", "LF", "CRLF"]).pack(side="left")
        self.clear_after_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(opt, text="发送后清空",
                        variable=self.clear_after_var).pack(side="left", padx=8)

        ttk.Label(tab_single, text="Ctrl+Enter 发送 · Enter 换行 · ↑↓ 历史",
                  foreground="#8a97a8").pack(anchor="w", pady=(5, 2))

        txwrap = ttk.Frame(tab_single)
        txwrap.pack(fill="x")
        self.send_text = tk.Text(txwrap, height=6, font=("Consolas", 10),
                                 wrap="word", relief="solid", borderwidth=1,
                                 bg="#ffffff", fg="#263247", insertbackground="#1d4ed8",
                                 highlightthickness=1, highlightbackground="#c6d2e1")
        sb2 = ttk.Scrollbar(txwrap, orient="vertical", command=self.send_text.yview)
        self.send_text.configure(yscrollcommand=sb2.set)
        self.send_text.pack(side="left", fill="x", expand=True)
        sb2.pack(side="right", fill="y")
        self.send_text.bind("<Control-Return>", lambda e: self.send_data())
        self.send_text.bind("<Up>", self._hist_up)
        self.send_text.bind("<Down>", self._hist_down)

        btnrow = ttk.Frame(tab_single)
        btnrow.pack(fill="x", pady=(6, 0))
        ttk.Button(btnrow, text="清空历史", command=self.clear_history).pack(side="left")
        ttk.Button(btnrow, text="发送", command=self.send_data).pack(side="right")

        ttk.Label(tab_single, text="发送历史（双击回填到输入框）",
                  foreground="#8a97a8").pack(anchor="w", pady=(8, 2))
        hist_wrap = ttk.Frame(tab_single)
        hist_wrap.pack(fill="both", expand=True)
        self.hist_list = tk.Listbox(
            hist_wrap, height=6, font=("Consolas", 9), relief="solid", borderwidth=1,
            bg="#ffffff", fg="#334155", highlightthickness=1,
            highlightbackground="#c6d2e1", activestyle="none")
        hsb = ttk.Scrollbar(hist_wrap, orient="vertical", command=self.hist_list.yview)
        self.hist_list.configure(yscrollcommand=hsb.set)
        self.hist_list.pack(side="left", fill="both", expand=True)
        hsb.pack(side="right", fill="y")
        self.hist_list.bind("<Double-Button-1>", self._on_hist_pick)

        # —— 多条循环 / 预设页 ——
        tab_cycle = ttk.Frame(nb, padding=6)
        nb.add(tab_cycle, text="多条循环/预设")
        cyc_bar = ttk.Frame(tab_cycle)
        cyc_bar.pack(fill="x")
        ttk.Button(cyc_bar, text="＋添加", command=self.add_preset_row).pack(side="left")
        ttk.Button(cyc_bar, text="保存", command=self.save_presets).pack(side="left", padx=4)
        self.cycle_btn = ttk.Button(cyc_bar, text="▶开始循环", command=self.toggle_cycle)
        self.cycle_btn.pack(side="left")
        ttk.Label(tab_cycle, text="勾选后按各自周期轮流发送，指令自动保存",
                  foreground="#8a97a8").pack(anchor="w", pady=(4, 2))

        list_wrap = ttk.Frame(tab_cycle)
        list_wrap.pack(fill="both", expand=True)
        self.preset_canvas = tk.Canvas(list_wrap, highlightthickness=0, bg="#f4f7fb")
        psb = ttk.Scrollbar(list_wrap, orient="vertical", command=self.preset_canvas.yview)
        self.preset_canvas.configure(yscrollcommand=psb.set)
        psb.pack(side="right", fill="y")
        self.preset_canvas.pack(side="left", fill="both", expand=True)
        self.preset_rows_frame = ttk.Frame(self.preset_canvas)
        self._preset_win = self.preset_canvas.create_window(
            (0, 0), window=self.preset_rows_frame, anchor="nw")
        self.preset_rows_frame.bind(
            "<Configure>",
            lambda e: self.preset_canvas.configure(scrollregion=self.preset_canvas.bbox("all")))
        self.preset_canvas.bind(
            "<Configure>",
            lambda e: self.preset_canvas.itemconfig(self._preset_win, width=e.width))

        # ===== 右栏：接收区 =====
        right = ttk.Frame(main)
        right.pack(side="left", fill="both", expand=True, padx=(10, 0))
        rxbar1 = ttk.Frame(right)
        rxbar1.pack(fill="x", pady=(0, 2))
        self.rx_mode = tk.StringVar(value="ASCII")
        ttk.Radiobutton(rxbar1, text="ASCII", variable=self.rx_mode,
                        value="ASCII", command=self._rerender).pack(side="left")
        ttk.Radiobutton(rxbar1, text="HEX", variable=self.rx_mode,
                        value="HEX", command=self._rerender).pack(side="left", padx=(6, 0))
        self.ts_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(rxbar1, text="时间戳", variable=self.ts_var,
                        command=self._rerender).pack(side="left", padx=8)
        self.autoscroll_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(rxbar1, text="自动滚动",
                        variable=self.autoscroll_var).pack(side="left")
        self.rx_count_var = tk.StringVar(value="Rx: 0 字节")
        ttk.Label(rxbar1, textvariable=self.rx_count_var,
                  foreground="#15803d").pack(side="right")

        rxbar2 = ttk.Frame(right)
        rxbar2.pack(fill="x", pady=(0, 3))
        ttk.Button(rxbar2, text="保存日志", command=self.save_log).pack(side="right")
        ttk.Button(rxbar2, text="清空接收", command=self.clear_recv).pack(
            side="right", padx=(0, 6))

        mid = ttk.Frame(right)
        mid.pack(fill="both", expand=True)
        self.recv = tk.Text(mid, height=12, bg="#eef2f7", fg="#334155",
                            insertbackground="#334155", font=("Consolas", 10),
                            wrap="word", relief="flat", padx=8, pady=6)
        sb = ttk.Scrollbar(mid, orient="vertical", command=self.recv.yview)
        self.recv.configure(yscrollcommand=sb.set)
        self.recv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.recv.tag_config("rx", foreground="#15803d")
        self.recv.tag_config("tx", foreground="#1d4ed8")
        self.recv.tag_config("err", foreground="#dc2626")
        self.recv.tag_config("info", foreground="#8a97a8")
        self.recv.configure(state="disabled")

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self._poll_queue)
        self.refresh_nodes()
        self._load_preset_rows()
        self._refresh_hist_list()
        self._append("选择节点和波特率后点“打开串口”；无权限点“获取root”。", "info")

    def refresh_nodes(self):
        def work():
            rc, out, err = run_cmd(
                [self.adb, "-s", self.serial, "shell",
                 "ls /dev/ttyUSB* /dev/ttyACM* /dev/ttyS* 2>/dev/null"], timeout=10)
            nodes = [l.strip() for l in (out or "").splitlines() if l.strip().startswith("/dev/")]
            self.after(0, self._fill_nodes, nodes)
        threading.Thread(target=work, daemon=True).start()

    def _fill_nodes(self, nodes):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self.devices = nodes
        self.dev_combo["values"] = nodes
        if nodes:
            pref = next((n for n in nodes if "ttyUSB" in n or "ttyACM" in n), nodes[0])
            self.dev_var.set(pref)
        else:
            self.dev_var.set("")
            self._append("未发现 ttyUSB/ttyACM/ttyS 节点（未插串口设备或驱动未绑定）。\n", "err")

    def toggle_open(self):
        if self.proc is not None:
            self.close_port()
        else:
            self.open_port()

    def open_port(self):
        dev = self.dev_var.get().strip()
        baud = self.baud_var.get().strip() or "115200"
        if not dev:
            messagebox.showwarning("提示", "请先选择串口节点。", parent=self)
            return
        cs = "cs8" if self.data_bits_var.get() == "8" else "cs7"
        parity = {"None": "-parenb", "Even": "parenb -parodd",
                  "Odd": "parenb parodd"}.get(self.parity_var.get(), "-parenb")
        stop = "cstopb" if self.stop_bits_var.get() == "2" else "-cstopb"
        cmd = "stty -F %s %s %s %s %s raw -echo 2>&1; cat %s" % (
            dev, baud, cs, parity, stop, dev)
        try:
            self.proc = subprocess.Popen(
                [self.adb, "-s", self.serial, "shell", cmd],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                bufsize=0, creationflags=NO_WINDOW)
        except Exception as e:
            self._append("打开失败：%s\n" % e, "err")
            return
        self.btn_open.configure(text="关闭串口")
        self.port_status_var.set("已打开 %s @ %s（%s/%s/%s）" % (
            dev, baud, self.data_bits_var.get(),
            self.parity_var.get(), self.stop_bits_var.get()))
        self._append("已打开 %s @ %s（%s/%s/%s raw 模式）\n" % (
            dev, baud, self.data_bits_var.get(),
            self.parity_var.get(), self.stop_bits_var.get()), "rx")
        self.reader_thread = threading.Thread(target=self._reader, daemon=True)
        self.reader_thread.start()

    def _reader(self):
        try:
            while self.proc is not None:
                chunk = self.proc.stdout.read(256)
                if not chunk:
                    break
                self.q.put(chunk)
        except Exception:
            pass

    def _poll_queue(self):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            while True:
                data = self.q.get_nowait()
                self._add_chunk(data, "rx")
        except queue.Empty:
            pass
        self.after(100, self._poll_queue)

    # ---------- 接收渲染 ----------
    def _fmt_body(self, data):
        if self.rx_mode.get() == "HEX":
            return " ".join("%02X" % b for b in data)
        return data.decode("utf-8", "replace")

    def _add_chunk(self, data, direction):
        ts = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
        self.chunks.append((ts, bytes(data), direction))
        if len(self.chunks) > 3000:
            self.chunks = self.chunks[-2000:]
        if direction == "rx":
            self.rx_bytes += len(data)
            self.rx_count_var.set("Rx: %d 字节" % self.rx_bytes)
        else:
            self.tx_bytes += len(data)
            self.tx_count_var.set("Tx: %d 字节" % self.tx_bytes)
        self._insert_chunk(ts, data, direction)

    def _insert_chunk(self, ts, data, direction):
        body = self._fmt_body(data)
        prefix = "→ " if direction == "tx" else "← "
        if self.ts_var.get():
            line = "[%s] %s%s" % (ts, prefix, body)
        else:
            line = prefix + body
        self.recv.configure(state="normal")
        self.recv.insert("end", line, "tx" if direction == "tx" else "rx")
        self.recv.configure(state="disabled")
        if self.autoscroll_var.get():
            self.recv.see("end")

    def _rerender(self):
        self.recv.configure(state="normal")
        self.recv.delete("1.0", "end")
        for ts, data, direction in self.chunks:
            body = self._fmt_body(data)
            prefix = "→ " if direction == "tx" else "← "
            if self.ts_var.get():
                line = "[%s] %s%s" % (ts, prefix, body)
            else:
                line = prefix + body
            self.recv.insert("end", line, "tx" if direction == "tx" else "rx")
        self.recv.configure(state="disabled")
        if self.autoscroll_var.get():
            self.recv.see("end")

    def clear_recv(self):
        self.chunks = []
        self.recv.configure(state="normal")
        self.recv.delete("1.0", "end")
        self.recv.configure(state="disabled")

    def save_log(self):
        path = filedialog.asksaveasfilename(
            title="保存串口日志", defaultextension=".txt",
            initialfile="串口日志_%s.txt" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"),
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")], parent=self)
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.recv.get("1.0", "end-1c"))
            self._append_err("日志已保存：%s" % path)
        except Exception as e:
            messagebox.showerror("保存失败", str(e), parent=self)

    # ---------- 发送历史 ----------
    def _hist_up(self, event):
        if self.send_text.index("insert").split(".")[0] != "1" or not self.tx_history:
            return
        if self.hist_idx == -1:
            self.hist_idx = len(self.tx_history) - 1
        elif self.hist_idx > 0:
            self.hist_idx -= 1
        self.send_text.delete("1.0", "end")
        self.send_text.insert("1.0", self.tx_history[self.hist_idx])
        return "break"

    def _hist_down(self, event):
        if self.send_text.index("insert").split(".")[0] != "1" or self.hist_idx == -1:
            return
        self.hist_idx += 1
        self.send_text.delete("1.0", "end")
        if self.hist_idx >= len(self.tx_history):
            self.hist_idx = -1
        else:
            self.send_text.insert("1.0", self.tx_history[self.hist_idx])
        return "break"

    def _refresh_hist_list(self):
        try:
            self.hist_list.delete(0, "end")
            if not self.tx_history:
                self.hist_list.insert("end", "（暂无发送历史）")
                self.hist_list.itemconfig(0, fg="#9aa7b8")
                return
            for item in reversed(self.tx_history[-50:]):
                one = item.replace("\r", "\\r").replace("\n", "\\n")
                self.hist_list.insert("end", one[:120])
        except Exception:
            pass

    def _on_hist_pick(self, event=None):
        sel = self.hist_list.curselection()
        if not sel:
            return
        idx = len(self.tx_history) - 1 - sel[0]
        if 0 <= idx < len(self.tx_history):
            self.send_text.delete("1.0", "end")
            self.send_text.insert("1.0", self.tx_history[idx])
            self.send_text.focus_set()

    def clear_history(self):
        self.tx_history = []
        self.hist_idx = -1
        self._refresh_hist_list()

    def _encode_payload(self, text):
        """按当前 ASCII/HEX 与行尾设置编码，返回 (raw_bytes, payload_str, error)。"""
        if self.tx_mode.get() == "HEX":
            cleaned = re.sub(r"[^0-9a-fA-F]", "", text)
            if len(cleaned) % 2 != 0:
                return None, None, "HEX 字节数必须为偶数，例如：01 03 00 00 00 02"
            raw = bytes.fromhex(cleaned)
            payload = "".join("\\x%02x" % b for b in raw)
            return raw, payload, None
        suffix = {"无": "", "CR": "\r", "LF": "\n", "CRLF": "\r\n"}[self.nl_var.get()]
        raw = (text + suffix).encode("utf-8")
        return raw, text + suffix, None

    def _write_worker(self, payload, dev):
        # 用 printf 写入设备节点；shlex.quote 保证特殊字符安全
        cmd = "printf '%s' " + shlex.quote(payload) + " > " + dev
        rc, out, err = run_cmd([self.adb, "-s", self.serial, "shell", cmd], timeout=10)
        if rc != 0:
            msg = (err or out).strip()[-160:]
            self.after(0, lambda: self._append_err("发送失败：%s" % msg))

    def _transmit(self, text, record_history=False, clear=False, silent=False):
        """发送一条文本；silent=True 用于循环/预设，不弹模态框、不清空输入框。"""
        if self.proc is None:
            if not silent:
                messagebox.showinfo("提示", "请先打开串口。", parent=self)
            return False
        if not text or not text.strip():
            return False
        raw, payload, err = self._encode_payload(text)
        if err:
            if not silent:
                messagebox.showerror("HEX 格式错误", err, parent=self)
            else:
                self._append_err(err)
            return False
        if record_history and text not in self.tx_history:
            self.tx_history.append(text)
            self.hist_idx = len(self.tx_history)
            self._refresh_hist_list()
        self._add_chunk(raw, "tx")
        dev = self.dev_var.get().strip()
        threading.Thread(target=self._write_worker, args=(payload, dev), daemon=True).start()
        if clear:
            self.send_text.delete("1.0", "end")
        return True

    def send_data(self):
        text = self.send_text.get("1.0", "end-1c")
        self._transmit(text, record_history=True,
                       clear=self.clear_after_var.get())

    # ---------------- 多条预设 / 周期循环 ----------------
    def _load_preset_rows(self):
        for p in (self.app.cfg.get("serial_presets") or []):
            self._add_preset_row(p)

    def _add_preset_row(self, data=None):
        data = data or {}
        row = {}
        card = ttk.Frame(self.preset_rows_frame)
        card.pack(fill="x", pady=3)

        line1 = ttk.Frame(card)
        line1.pack(fill="x")
        en = tk.BooleanVar(value=bool(data.get("enabled", True)))
        ttk.Checkbutton(line1, variable=en,
                        command=self._schedule_save_presets).pack(side="left")
        cmd_var = tk.StringVar(value=data.get("cmd", ""))
        ent = ttk.Entry(line1, textvariable=cmd_var)
        ent.pack(side="left", fill="x", expand=True, padx=(4, 4))
        ttk.Button(line1, text="删除", width=4,
                   command=lambda: self._remove_preset_row(row)).pack(side="left")

        line2 = ttk.Frame(card)
        line2.pack(fill="x", pady=(3, 0))
        ttk.Label(line2, text="周期(ms)").pack(side="left")
        iv = tk.StringVar(value=str(data.get("interval", 1000)))
        ttk.Entry(line2, textvariable=iv, width=8).pack(side="left", padx=(4, 10))
        ttk.Button(line2, text="立即发送", width=8,
                   command=lambda: self._send_preset_now(row)).pack(side="left")

        row.update(frame=card, en=en, cmd=cmd_var, iv=iv, entry=ent)
        self._preset_rows.append(row)
        cmd_var.trace_add("write", lambda *_: self._schedule_save_presets())
        iv.trace_add("write", lambda *_: self._schedule_save_presets())
        return row

    def add_preset_row(self):
        row = self._add_preset_row({"cmd": "", "interval": 1000, "enabled": True})
        try:
            row["entry"].focus_set()
        except Exception:
            pass
        self._schedule_save_presets()

    def _remove_preset_row(self, row):
        try:
            row["frame"].destroy()
        except Exception:
            pass
        if row in self._preset_rows:
            self._preset_rows.remove(row)
        self._schedule_save_presets()

    def _send_preset_now(self, row):
        cmd = row["cmd"].get().strip()
        if cmd:
            self._transmit(cmd, silent=True)

    def _collect_presets(self):
        out = []
        for r in self._preset_rows:
            cmd = r["cmd"].get().strip()
            if not cmd:
                continue
            try:
                iv = max(50, int(float(r["iv"].get())))
            except Exception:
                iv = 1000
            out.append({"cmd": cmd, "interval": iv,
                        "enabled": bool(r["en"].get())})
        self.presets = out
        return out

    def _schedule_save_presets(self):
        if self._preset_save_timer is not None:
            try:
                self.after_cancel(self._preset_save_timer)
            except Exception:
                pass
        self._preset_save_timer = self.after(500, self.save_presets)

    def save_presets(self):
        presets = self._collect_presets()
        try:
            self.app.cfg["serial_presets"] = presets
            save_config(self.app.cfg)
            self.port_status_var.set("预设已保存（%d 条）" % len(presets))
        except Exception as e:
            self._append_err("保存预设失败：%s" % e)

    def toggle_cycle(self):
        if self.cycle_running:
            self.stop_cycle()
        else:
            self.start_cycle()

    def start_cycle(self):
        if self.proc is None:
            messagebox.showinfo("提示", "请先打开串口。", parent=self)
            return
        presets = self._collect_presets()
        enabled = [p for p in presets if p.get("enabled")]
        if not enabled:
            messagebox.showinfo("提示", "请先添加并勾选至少一条有效指令。", parent=self)
            return
        self.cycle_running = True
        self.cycle_btn.configure(text="■ 停止循环")
        now = time.time() * 1000
        self._next_due = {}
        for i, p in enumerate(presets):
            if p.get("enabled"):
                self._next_due[i] = now  # 第一轮立即发送
        self._cycle_tick()

    def stop_cycle(self):
        self.cycle_running = False
        if self.cycle_timer is not None:
            try:
                self.after_cancel(self.cycle_timer)
            except Exception:
                pass
            self.cycle_timer = None
        try:
            self.cycle_btn.configure(text="▶ 开始循环")
        except Exception:
            pass
        try:
            self.port_status_var.set("循环发送已停止")
        except Exception:
            pass

    def _cycle_tick(self):
        if not self.cycle_running:
            return
        now = time.time() * 1000
        for i, p in enumerate(self.presets):
            if not p.get("enabled") or not p.get("cmd"):
                continue
            if now >= self._next_due.get(i, 0):
                self._transmit(p["cmd"], silent=True)
                self._next_due[i] = now + max(50, int(p.get("interval", 1000)))
        self.cycle_timer = self.after(100, self._cycle_tick)

    def try_root(self):
        self._append("正在请求 adb root，若网络 ADB 短暂断开属正常，主界面会自动重连。\n", "err")
        threading.Thread(target=lambda: run_cmd(
            [self.adb, "-s", self.serial, "root"], timeout=15), daemon=True).start()

    def close_port(self):
        try:
            self.stop_cycle()
        except Exception:
            pass
        if self.proc is not None:
            try:
                self.proc.terminate()
            except Exception:
                pass
            self.proc = None
        self.btn_open.configure(text="打开串口")
        self.port_status_var.set("串口未打开")
        self._append("串口已关闭。\n", "err")

    def _append(self, text, tag="err"):
        self.recv.configure(state="normal")
        self.recv.insert("end", text, tag)
        self.recv.configure(state="disabled")
        if self.autoscroll_var.get():
            self.recv.see("end")

    def _append_err(self, text):
        self._append(text, "err")

    def on_close(self):
        try:
            self.stop_cycle()
        except Exception:
            pass
        self.close_port()
        self.destroy()


# ----------------------------------------------------------------------------
# 相机控制台（拍照 / 录像 / 停止 / 前后切换；动态定位控件坐标点击）
# ----------------------------------------------------------------------------
class CameraWindow(tk.Toplevel):
    CAM_PKG = "com.android.camera2"

    def __init__(self, master, adb_path, serial):
        super().__init__(master)
        self.app = master
        self.adb = adb_path
        self.serial = serial
        self.title("相机控制台 - %s" % serial)
        self.geometry("700x660")
        self.minsize(640, 580)
        self.configure(bg="#dde5ee")
        self.busy = False
        self.mode = None          # photo / video
        self.facing = None        # 0 后 / 1 前
        self.recording = False
        self.buttons = []

        top = ttk.LabelFrame(self, text="相机状态", padding=(10, 6))
        top.pack(fill="x", padx=10, pady=(10, 6))
        head = ttk.Frame(top)
        head.pack(fill="x")
        self.result_var = tk.StringVar(value="就绪：点击下方按钮，操作是否成功会在此明确提示。")
        self.result_label = tk.Label(
            head, textvariable=self.result_var,
            font=("Microsoft YaHei UI", 10, "bold"), fg="#475569", anchor="w")
        self.result_label.pack(side="left", fill="x", expand=True)
        ttk.Button(head, text="刷新状态", command=self.refresh_state).pack(side="right")
        self.state_var = tk.StringVar(value="尚未读取到相机界面。")
        ttk.Label(top, textvariable=self.state_var,
                  font=("Microsoft YaHei UI", 9), foreground="#64748b").pack(
            anchor="w", pady=(3, 0))

        grid = ttk.Frame(self, padding=(10, 0))
        grid.pack(fill="x")
        actions = [
            ("打开拍照界面", self.open_photo, "正在打开拍照界面…"),
            ("打开录像界面", self.open_video, "正在打开录像界面…"),
            ("📷 拍照", self.take_photo, "正在拍照…"),
            ("● 开始录像", self.start_record, "正在开始录像…"),
            ("■ 停止录像", self.stop_record, "正在停止录像…"),
            ("🔄 切换前/后摄像头", self.switch_camera, "正在切换摄像头…"),
        ]
        for i, (text, fn, busy) in enumerate(actions):
            r, c = divmod(i, 2)
            b = ttk.Button(grid, text=text,
                           command=lambda f=fn, bz=busy: self._run(f, bz))
            b.grid(row=r, column=c, padx=4, pady=4, sticky="ew")
            self.buttons.append(b)
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)

        # ---- 设备照片/视频列表（勾选后拉取）----
        media = ttk.LabelFrame(self, text="设备照片 / 视频（按住 Ctrl 多选，再拉取到电脑）",
                               padding=(8, 6))
        media.pack(fill="x", padx=10, pady=(4, 4))
        mbar1 = ttk.Frame(media)
        mbar1.pack(fill="x")
        ttk.Label(mbar1, text="目录").pack(side="left")
        self.media_dir_var = tk.StringVar(value="/sdcard/DCIM/Camera")
        self.media_dir_cb = ttk.Combobox(
            mbar1, textvariable=self.media_dir_var, width=30,
            values=["/sdcard/DCIM/Camera", "/sdcard/Pictures", "/sdcard/Movies",
                    "/sdcard/AD_VIDEO", "/sdcard/Download"])
        self.media_dir_cb.pack(side="left", padx=(4, 6))
        self.media_dir_cb.bind("<<ComboboxSelected>>", lambda e: self.refresh_media())
        self.media_dir_cb.bind("<Return>", lambda e: self.refresh_media())
        self.btn_media_refresh = ttk.Button(mbar1, text="刷新列表",
                                            command=self.refresh_media)
        self.btn_media_refresh.pack(side="left")
        ttk.Button(mbar1, text="在文件管理器打开",
                   command=self.open_in_file_manager).pack(side="left", padx=6)
        self.media_stat_var = tk.StringVar(value="")
        ttk.Label(mbar1, textvariable=self.media_stat_var,
                  foreground="#64748b").pack(side="right")

        mbar2 = ttk.Frame(media)
        mbar2.pack(fill="x", pady=(6, 0))
        self.btn_select_all = ttk.Button(mbar2, text="全选", command=self.select_all_media)
        self.btn_select_all.pack(side="left")
        self.btn_pull_sel = ttk.Button(mbar2, text="拉取选中到电脑",
                                       command=self.pull_selected_media)
        self.btn_pull_sel.pack(side="left", padx=6)
        self.btn_pull_all = ttk.Button(mbar2, text="拉取当前目录全部",
                                       command=self.pull_all_media)
        self.btn_pull_all.pack(side="left")

        mwrap = ttk.Frame(media)
        mwrap.pack(fill="x", pady=(6, 0))
        mcols = ("name", "size", "time", "status")
        self.media_tree = ttk.Treeview(mwrap, columns=mcols, show="headings",
                                       height=5, selectmode="extended")
        self.media_tree.heading("name", text="文件名")
        self.media_tree.heading("size", text="大小")
        self.media_tree.heading("time", text="修改时间")
        self.media_tree.heading("status", text="状态")
        self.media_tree.column("name", width=300, anchor="w")
        self.media_tree.column("size", width=80, anchor="e", stretch=False)
        self.media_tree.column("time", width=130, anchor="center", stretch=False)
        self.media_tree.column("status", width=120, anchor="center", stretch=False)
        msb = ttk.Scrollbar(mwrap, orient="vertical", command=self.media_tree.yview)
        self.media_tree.configure(yscrollcommand=msb.set)
        self.media_tree.grid(row=0, column=0, sticky="ew")
        msb.grid(row=0, column=1, sticky="ns")
        mwrap.columnconfigure(0, weight=1)

        bottom = ttk.Frame(self, padding=(10, 2))
        bottom.pack(fill="x")
        ttk.Button(bottom, text="关闭相机", command=self.close_camera).pack(side="right")

        logf = ttk.LabelFrame(self, text="操作日志", padding=6)
        logf.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self.logbox = tk.Text(logf, height=8, bg="#eef2f7", fg="#334155",
                              font=("Consolas", 9), relief="flat", padx=6, pady=4)
        self.logbox.pack(fill="both", expand=True)
        self.logbox.configure(state="disabled")

        self.media_loading = False
        self.after(300, self.refresh_state)
        self.after(500, self.refresh_media)

    # ---------- 设备媒体列表 / 拉取 ----------
    def _fmt_size(self, n):
        try:
            n = float(n)
        except (TypeError, ValueError):
            return ""
        if n >= 1024 * 1024 * 1024:
            return "%.2f GB" % (n / 1024 / 1024 / 1024)
        if n >= 1024 * 1024:
            return "%.1f MB" % (n / 1024 / 1024)
        if n >= 1024:
            return "%.1f KB" % (n / 1024)
        return "%d B" % n

    def _list_media_names(self, remote_dir):
        """返回目录下文件名集合（用于录像封装等待）。"""
        rc, out, err = self._shell(
            "ls -1 %s/ 2>/dev/null" % shlex.quote(remote_dir.rstrip("/")),
            timeout=12)
        names = set()
        for line in (out or "").splitlines():
            n = line.strip()
            if n and n not in (".", ".."):
                names.add(n)
        return names

    def refresh_media(self):
        if self.media_loading:
            return
        remote_dir = self.media_dir_var.get().strip()
        if not remote_dir:
            return
        self.media_loading = True
        self.btn_media_refresh.configure(state="disabled")
        self.media_stat_var.set("正在读取…")
        threading.Thread(target=self._media_worker, args=(remote_dir,),
                        daemon=True).start()

    def _media_worker(self, remote_dir):
        try:
            rc, out, err = self._shell(
                "ls -lt %s/ 2>/dev/null" % shlex.quote(remote_dir.rstrip("/")),
                timeout=20)
            items = []
            for line in (out or "").splitlines():
                if not line or line.startswith("total"):
                    continue
                # Android toybox：权限 链接 属主 属组 大小 日期 时间 名称（共8列）
                parts = line.split(None, 7)
                if len(parts) < 8 or parts[0].startswith("d"):
                    continue
                size = parts[4] if parts[4].isdigit() else 0
                mtime = "%s %s" % (parts[5], parts[6])
                name = parts[7].strip()
                if name in (".", ".."):
                    continue
                is_tmp = name.lower().endswith(".tmp")
                items.append({
                    "name": name,
                    "size": size,
                    "time": mtime,
                    "tmp": is_tmp,
                    "path": remote_dir.rstrip("/") + "/" + name,
                })
            self.after(0, lambda: self._render_media(items, remote_dir))
        except Exception as e:
            self.after(0, lambda: self._media_fail(str(e)))
        finally:
            self.after(0, self._media_done)

    def _render_media(self, items, remote_dir):
        try:
            if not self.winfo_exists():
                return
            self.media_tree.delete(*self.media_tree.get_children())
            n_tmp = 0
            for it in items:
                status = "录像未完成(.tmp)" if it["tmp"] else "可拉取"
                if it["tmp"]:
                    n_tmp += 1
                self.media_tree.insert(
                    "", "end", iid=it["path"],
                    values=(it["name"], self._fmt_size(it["size"]),
                            it["time"], status))
            if not items:
                self.media_stat_var.set("该目录没有文件")
            elif n_tmp:
                self.media_stat_var.set("共%d个（%d个封装中）" % (len(items), n_tmp))
            else:
                self.media_stat_var.set("共%d个" % len(items))
        except tk.TclError:
            pass

    def _media_fail(self, msg):
        try:
            self.media_stat_var.set("读取失败：%s" % msg[-60:])
        except tk.TclError:
            pass

    def _media_done(self):
        self.media_loading = False
        try:
            self.btn_media_refresh.configure(state="normal")
        except tk.TclError:
            pass

    def select_all_media(self):
        try:
            children = self.media_tree.get_children()
            if children and len(self.media_tree.selection()) == len(children):
                self.media_tree.selection_remove(children)
            else:
                self.media_tree.selection_set(children)
        except tk.TclError:
            pass

    def _ask_local_dir(self):
        return filedialog.askdirectory(title="选择照片/视频保存到的本地文件夹",
                                       parent=self)

    def pull_selected_media(self):
        paths = list(self.media_tree.selection())
        if not paths:
            messagebox.showinfo("提示", "请先在列表中选择要拉取的文件（可按住 Ctrl 多选）。",
                                parent=self)
            return
        self._pull_paths(paths)

    def pull_all_media(self):
        all_paths = list(self.media_tree.get_children())
        if not all_paths:
            messagebox.showinfo("提示", "当前目录没有可拉取的文件。", parent=self)
            return
        tmp_paths = [p for p in all_paths if p.lower().endswith(".tmp")]
        if tmp_paths:
            if not messagebox.askyesno(
                    "存在未完成录像",
                    "有 %d 个文件仍是 .tmp（录像可能未正常结束/封装），拉取后通常无法播放。\n"
                    "是否跳过这些 .tmp，只拉取已完成的照片/视频？\n\n"
                    "“是”=跳过 .tmp；“否”=连 .tmp 一起拉取。" % len(tmp_paths),
                    parent=self):
                paths = all_paths
            else:
                paths = [p for p in all_paths if not p.lower().endswith(".tmp")]
        else:
            paths = all_paths
        if not paths:
            messagebox.showinfo("提示", "没有可拉取的已完成文件。", parent=self)
            return
        self._pull_paths(paths)

    def _pull_paths(self, paths):
        local = self._ask_local_dir()
        if not local:
            return
        self.log("开始拉取 %d 个文件到 %s …" % (len(paths), local))
        self._set_media_buttons(False)
        threading.Thread(target=self._pull_worker, args=(paths, local),
                         daemon=True).start()

    def _set_media_buttons(self, enabled):
        state = "normal" if enabled else "disabled"
        for b in (self.btn_media_refresh, self.btn_select_all,
                  self.btn_pull_sel, self.btn_pull_all):
            try:
                b.configure(state=state)
            except tk.TclError:
                pass

    def _pull_worker(self, paths, local):
        ok = 0
        for remote in paths:
            name = remote.rsplit("/", 1)[-1]
            rc, out, err = run_cmd(
                [self.adb, "-s", self.serial, "pull", remote, local], timeout=300)
            text = ((out or "") + (err or "")).strip()
            good = rc == 0 and ("1 file pulled" in text.lower() or rc == 0)
            if good:
                ok += 1
            self.after(0, lambda n=name, t=text, g=good:
                       self.log("%s：%s" % (n, "已拉取" if g else ("失败 " + t[-120:])),
                                "ok" if g else "err"))
        self.after(0, lambda: self.log("拉取完成：成功 %d/%d，保存目录：%s"
                                       % (ok, len(paths), local),
                                       "ok" if ok == len(paths) else "warn"))
        self.after(0, lambda: self._set_media_buttons(True))

    def open_in_file_manager(self):
        remote_dir = self.media_dir_var.get().strip() or "/sdcard/DCIM/Camera"
        try:
            self.app.open_file_manager(remote_dir)
        except Exception as e:
            self.log("打开文件管理器失败：%s" % e, "err")

    # ---------- 基础 ----------
    def log(self, text, tag=None):
        def _do():
            try:
                if not self.winfo_exists():
                    return
                self.logbox.configure(state="normal")
                self.logbox.insert("end", text + "\n", tag)
                self.logbox.see("end")
                self.logbox.configure(state="disabled")
            except tk.TclError:
                pass
        try:
            self.after(0, _do)
        except tk.TclError:
            pass

    def _set_state(self, text):
        try:
            if self.winfo_exists():
                self.state_var.set(text)
        except tk.TclError:
            pass

    def _set_result(self, text, kind="info"):
        colors = {"ok": "#15803d", "err": "#dc2626", "warn": "#b45309",
                  "busy": "#1d4ed8", "info": "#475569"}

        def _do():
            try:
                if self.winfo_exists():
                    self.result_var.set(text)
                    self.result_label.configure(fg=colors.get(kind, "#475569"))
            except tk.TclError:
                pass
        try:
            self.after(0, _do)
        except tk.TclError:
            pass

    def _shell(self, cmd, timeout=20):
        return run_cmd([self.adb, "-s", self.serial, "shell", cmd], timeout=timeout)

    def _tap(self, x, y):
        return self._shell("input tap %d %d" % (int(x), int(y)), timeout=10)

    def _run(self, fn, busy_text="正在执行…"):
        if self.busy:
            return
        self.busy = True
        for b in self.buttons:
            b.configure(state="disabled")
        self._set_result(busy_text, "busy")

        def work():
            res = None
            try:
                res = fn()
            except Exception as e:
                res = (False, "操作异常：%s" % e)
            finally:
                try:
                    self.after(0, lambda: self._finish(res))
                except tk.TclError:
                    pass
        threading.Thread(target=work, daemon=True).start()

    def _finish(self, res=None):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self.busy = False
        for b in self.buttons:
            try:
                b.configure(state="normal")
            except tk.TclError:
                pass
        if isinstance(res, tuple) and len(res) >= 2:
            ok, msg = res[0], res[1]
            if ok is True:
                self._set_result("✓ " + msg, "ok")
            elif ok is False:
                self._set_result("✗ " + msg, "err")
            else:
                self._set_result(msg, "warn")
        # 延迟刷新实时状态，避免与动作末尾的 dump 并发写同一 XML
        self.after(500, self.refresh_state)

    def _dump_nodes(self):
        """dump 当前界面，返回可解析节点列表；失败重试。"""
        for _ in range(2):
            rc, out, err = self._shell(
                "uiautomator dump /sdcard/.cam_ui.xml >/dev/null 2>&1; "
                "cat /sdcard/.cam_ui.xml", timeout=15)
            xml = out or ""
            if "<hierarchy" in xml:
                try:
                    root = ET.fromstring(xml)
                except Exception:
                    time.sleep(0.4)
                    continue
                nodes = []
                for n in root.iter("node"):
                    b = n.get("bounds", "")
                    m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", b)
                    center = None
                    if m:
                        x1, y1, x2, y2 = map(int, m.groups())
                        center = ((x1 + x2) // 2, (y1 + y2) // 2)
                    rid = n.get("resource-id", "")
                    nodes.append({
                        "rid": rid.split("/")[-1],
                        "desc": n.get("content-desc", ""),
                        "text": n.get("text", ""),
                        "clickable": n.get("clickable", "false") == "true",
                        "center": center,
                    })
                return nodes
            time.sleep(0.4)
        return []

    def _wait_nodes(self, predicate, timeout=5.0, interval=0.35):
        """轮询 dump 直到 predicate(nodes) 为真或超时，返回最后一次节点。"""
        deadline = time.time() + timeout
        nodes = []
        while time.time() < deadline:
            nodes = self._dump_nodes()
            if nodes and predicate(nodes):
                return nodes
            time.sleep(interval)
        return nodes

    def _find(self, nodes, rid=None, desc=None, text=None, clickable_only=True):
        for n in nodes:
            if clickable_only and not n["clickable"]:
                continue
            if rid is not None and n["rid"] != rid:
                continue
            if desc is not None and desc not in n["desc"]:
                continue
            if text is not None and text not in n["text"]:
                continue
            if n["center"]:
                return n
        return None

    def _is_recording(self, nodes):
        for n in nodes:
            if n["rid"] == "recording_time" and re.search(r"\d+:\d+", n["text"] or ""):
                return True
        return False

    def _current_facing(self, nodes):
        t = self._find(nodes, rid="camera_toggle_button", clickable_only=False)
        if t:
            if "前" in t["desc"]:
                return 1
            if "后" in t["desc"]:
                return 0
        return self.facing

    def refresh_state(self):
        if self.busy:
            return
        def work():
            nodes = self._dump_nodes()
            if not nodes:
                self.after(0, lambda: self._set_state("无法读取相机界面（相机未打开或正在切换）。"))
                return
            self.recording = self._is_recording(nodes)
            self.facing = self._current_facing(nodes)
            mode_txt = {"photo": "拍照模式", "video": "录像模式"}.get(self.mode, "未知模式")
            face_txt = "前置" if self.facing == 1 else ("后置" if self.facing == 0 else "未知")
            rec_txt = "● 正在录像" if self.recording else "未在录像"
            self.after(0, lambda: self._set_state(
                "%s · %s · %s" % (mode_txt, face_txt, rec_txt)))
        threading.Thread(target=work, daemon=True).start()

    # ---------- 动作 ----------
    def _launch(self, action):
        # 已运行实例会忽略 action/extra，必须先 force-stop 再启动
        self._shell("am force-stop %s" % self.CAM_PKG, timeout=10)
        time.sleep(0.8)
        self._shell("am start -a %s" % action, timeout=10)

    def open_photo(self):
        self.log("正在打开拍照界面…")
        self._launch("android.media.action.STILL_IMAGE_CAMERA")
        self.mode = "photo"
        nodes = self._wait_nodes(
            lambda ns: self._find(ns, rid="shutter_button") is not None, timeout=7)
        if self._find(nodes, rid="shutter_button"):
            self.log("拍照界面已打开。", "ok")
            return True, "拍照界面已打开，可以拍照。"
        self.log("未能确认拍照界面，可能启动较慢。", "warn")
        return None, "已发送打开指令，但未检测到快门，请查看投屏画面。"

    def open_video(self):
        self.log("正在打开录像界面…")
        self._launch("android.media.action.VIDEO_CAMERA")
        self.mode = "video"
        nodes = self._wait_nodes(
            lambda ns: self._find(ns, rid="shutter_button") is not None, timeout=7)
        if self._find(nodes, rid="shutter_button"):
            self.log("录像界面已打开。", "ok")
            return True, "录像界面已打开，点“开始录像”。"
        self.log("未能确认录像界面，可能启动较慢。", "warn")
        return None, "已发送打开指令，但未检测到录制按钮，请查看投屏画面。"

    def take_photo(self):
        nodes = self._dump_nodes()
        btn = self._find(nodes, rid="shutter_button")
        if btn:
            rc, out, err = self._tap(*btn["center"])
            if rc == 0:
                self.log("已点击快门拍照。", "ok")
                return True, "已按下快门，照片已拍摄（可点“拉取照片/视频”）。"
            return False, "点击快门失败：%s" % ((err or out).strip()[-80:])
        rc, out, err = self._shell("input keyevent 27", timeout=10)
        if rc == 0:
            self.log("未定位到快门按钮，已发送快门按键。", "warn")
            return None, "未找到快门按钮，已发送系统拍照键，请确认是否拍下。"
        return False, "未找到快门且按键发送失败：%s" % ((err or out).strip()[-80:])

    def start_record(self):
        if self.mode != "video":
            self.log("先切换到录像模式…")
            self._launch("android.media.action.VIDEO_CAMERA")
            self.mode = "video"
            self._wait_nodes(
                lambda ns: self._find(ns, rid="shutter_button") is not None, timeout=7)
        nodes = self._dump_nodes()
        if self._is_recording(nodes):
            self.log("已经在录像中，无需重复开始。", "warn")
            return None, "已经在录像中，无需重复开始。"
        btn = self._find(nodes, rid="shutter_button")
        if not btn:
            self.log("未找到录制按钮，请确认已进入录像界面。", "err")
            return False, "未找到录制按钮，请确认已进入录像界面。"
        rc, out, err = self._tap(*btn["center"])
        if rc != 0:
            return False, "点击录制按钮失败：%s" % ((err or out).strip()[-80:])
        nodes = self._wait_nodes(self._is_recording, timeout=3.5)
        if self._is_recording(nodes):
            self.recording = True
            self.log("● 录像已开始，点“停止录像”结束（视频存于 DCIM/Camera）。", "ok")
            return True, "录像已开始，点“停止录像”结束。"
        self.log("点击后未检测到计时，可能未开始，请在投屏画面确认。", "warn")
        return None, "已点击录制，但未检测到计时，请在投屏画面确认。"

    def stop_record(self):
        nodes = self._dump_nodes()
        if not self._is_recording(nodes):
            self.log("当前未在录像。", "warn")
            return None, "当前未在录像。"
        # 记录停止前正在写入的 .tmp，用于判断封装是否完成
        before_tmp = {n for n in self._list_media_names("/sdcard/DCIM/Camera")
                      if n.lower().endswith(".tmp")}
        btn = self._find(nodes, rid="shutter_button")
        if btn:
            rc, out, err = self._tap(*btn["center"])
            if rc != 0:
                return False, "点击停止按钮失败：%s" % ((err or out).strip()[-80:])
        else:
            self._shell("input keyevent 27", timeout=10)
        nodes = self._wait_nodes(lambda ns: not self._is_recording(ns), timeout=3.0)
        self.recording = False
        if self._is_recording(nodes):
            self.log("已发送停止指令，但界面仍显示计时，请确认。", "warn")
            return None, "已发送停止指令，但界面仍显示计时，请确认。"
        # 等待相机把 .tmp 封装成可播放的 mp4（最多约 18 秒）
        self.log("正在等待视频封装完成…")
        finalized = True
        if before_tmp:
            finalized = False
            for _ in range(12):
                time.sleep(1.5)
                now = self._list_media_names("/sdcard/DCIM/Camera")
                if not (before_tmp & now):
                    finalized = True
                    break
        self.after(0, self.refresh_media)
        if finalized:
            self.log("■ 录像已停止并封装完成，可在下方列表勾选拉取。", "ok")
            return True, "录像已停止并保存到 DCIM/Camera，可在下方列表拉取。"
        self.log("视频仍在封装（.tmp），请稍等几秒后点“刷新列表”。", "warn")
        return None, "已停止录制，但视频仍在封装（.tmp），稍等几秒点“刷新列表”。"

    def _find_toggle_with_menu(self):
        """展开选项菜单并等待 camera_toggle 出现，返回 (按钮节点, 界面节点)。"""
        nodes = []
        for _ in range(2):
            nodes = self._dump_nodes()
            btn = self._find(nodes, rid="camera_toggle_button")
            if btn:
                return btn, nodes
            opt = (self._find(nodes, rid="mode_options_toggle")
                   or self._find(nodes, desc="选项"))
            if opt:
                self._tap(*opt["center"])
            # 等待菜单动画与控件出现
            for _ in range(5):
                time.sleep(0.3)
                nodes = self._dump_nodes()
                btn = self._find(nodes, rid="camera_toggle_button")
                if btn:
                    return btn, nodes
        return None, nodes

    def switch_camera(self):
        # 每次都重新展开菜单、取最新坐标，保证可以连续反复切换
        btn, nodes = self._find_toggle_with_menu()
        if btn:
            before = self._current_facing(nodes)
            if before is not None:
                self.facing = before
            rc, out, err = self._tap(*btn["center"])
            if rc != 0:
                return False, "点击切换按钮失败：%s" % ((err or out).strip()[-80:])
            target = 1 - (self.facing if self.facing is not None else 0)
            final = self._wait_nodes(
                lambda ns: self._current_facing(ns) == target, timeout=3.0)
            nowf = self._current_facing(final)
            self.facing = nowf if nowf is not None else target
            self.log("已切换到%s摄像头；再点一次可切回另一个。"
                     % ("前置" if self.facing == 1 else "后置"), "ok")
            return True, "已切换到%s摄像头。" % (
                "前置" if self.facing == 1 else "后置")
        # 兜底：force-stop + CAMERA_FACING extra 重启（仅在界面按钮找不到时）
        new_facing = 1 - (self.facing or 0)
        self.log("界面未找到切换按钮，尝试用参数重启相机…", "warn")
        self._shell("am force-stop %s" % self.CAM_PKG, timeout=10)
        time.sleep(0.6)
        action = ("android.media.action.VIDEO_CAMERA" if self.mode == "video"
                  else "android.media.action.STILL_IMAGE_CAMERA")
        self._shell(
            "am start -a %s --ei android.intent.extras.CAMERA_FACING %d"
            % (action, new_facing), timeout=10)
        self.facing = new_facing
        nodes = self._wait_nodes(
            lambda ns: self._find(ns, rid="shutter_button") is not None, timeout=6)
        if self._find(nodes, rid="shutter_button"):
            self.log("已按参数重启相机（%s）。"
                     % ("前置" if new_facing == 1 else "后置"), "ok")
            return True, "界面按钮未找到，已重启相机并切换到%s。" % (
                "前置" if new_facing == 1 else "后置")
        return None, "已尝试重启切换到%s，但未确认界面，请查看投屏。" % (
            "前置" if new_facing == 1 else "后置")

    def close_camera(self):
        self._shell("am force-stop %s" % self.CAM_PKG, timeout=10)
        self.mode = None
        self.recording = False
        self.log("相机已关闭。", "dim")
        return True, "相机已关闭。"


# ----------------------------------------------------------------------------
# ONVIF 客户端（纯标准库）：局域网 WS-Discovery 发现 + 账号认证 + GetStreamUri
# 注意：ONVIF 本身不传视频，只负责发现/管理/取流地址；拿到的通常是 RTSP URL。
# ----------------------------------------------------------------------------
def _onvif_localname(tag):
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _onvif_find_first(root, name):
    for e in root.iter():
        if _onvif_localname(e.tag) == name:
            return e
    return None


def _onvif_find_all(root, name):
    return [e for e in root.iter() if _onvif_localname(e.tag) == name]


def _onvif_fault_text(xml):
    """从 SOAP Fault 中提取可读的错误原因（含常见错误的中文解释）。"""
    if not xml:
        return ""
    try:
        root = ET.fromstring(xml)
        vals = []
        for e in root.iter():
            ln = _onvif_localname(e.tag)
            if ln in ("Text", "Value") and (e.text or "").strip():
                vals.append(e.text.strip())
        text = " ".join(vals)
    except Exception:
        text = re.sub(r"<[^>]+>", " ", xml)
        text = re.sub(r"\s+", " ", text).strip()
    low = text.lower()
    if "nosource" in low or "does not exist" in low:
        return "视频源 token 不存在（设备固件差异，已尝试 SourceToken）"
    if "notauthorized" in low or "unauthorized" in low or "security" in low or "auth" in low:
        return "账号密码错误、无该功能权限，或设备要求先在官方 App 开启 ONVIF"
    if "actionnotsupported" in low or "not supported" in low:
        return "该设备/固件不支持此 ONVIF 操作"
    if "invalidargval" in low or "invalid argument" in low:
        return "参数被设备拒绝（可能不支持该取值）"
    return text[:300]


def _onvif_soap_post(url, body, timeout=8):
    import urllib.request
    import urllib.error
    data = body.encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/soap+xml; charset=utf-8")
    req.add_header("Content-Length", str(len(data)))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "ignore")
        except Exception:
            pass
        msg = _onvif_fault_text(detail) or ("HTTP %s %s" % (e.code, e.reason))
        raise RuntimeError(msg)


def _onvif_security_header(user, pwd):
    import base64
    import hashlib
    import uuid as _uuid
    nonce = os.urandom(16)
    created = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    digest = base64.b64encode(
        hashlib.sha1(nonce + created.encode("utf-8") + (pwd or "").encode("utf-8")).digest()
    ).decode("ascii")
    nonce_b64 = base64.b64encode(nonce).decode("ascii")
    return (
        '<s:Header><wsse:Security s:mustUnderstand="1" '
        'xmlns:wsse="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">'
        '<wsse:UsernameToken>'
        '<wsse:Username>%s</wsse:Username>'
        '<wsse:Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">%s</wsse:Password>'
        '<wsse:Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary">%s</wsse:Nonce>'
        '<wsu:Created xmlns:wsu="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">%s</wsu:Created>'
        '</wsse:UsernameToken></wsse:Security></s:Header>'
        % (user or "", digest, nonce_b64, created)
    )


def _onvif_envelope(inner, user, pwd):
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:tds="http://www.onvif.org/ver10/device/wsdl" '
        'xmlns:trt="http://www.onvif.org/ver10/media/wsdl" '
        'xmlns:tt="http://www.onvif.org/ver10/schema">'
        + (_onvif_security_header(user, pwd) if user else "")
        + '<s:Body>' + inner + '</s:Body></s:Envelope>'
    )


def onvif_discover(timeout=3.0):
    """WS-Discovery 局域网发现，返回 [(ip, xaddr)]，去重。"""
    import socket
    import uuid as _uuid
    msg = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
        'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
        'xmlns:dn="http://www.onvif.org/ver10/network/wsdl">'
        '<s:Header>'
        '<a:Action s:mustUnderstand="1">http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</a:Action>'
        '<a:MessageID>urn:uuid:%s</a:MessageID>'
        '<a:ReplyTo><a:Address>http://schemas.xmlsoap.org/ws/2004/08/addressing/role/anonymous</a:Address></a:ReplyTo>'
        '<a:To s:mustUnderstand="1">urn:schemas-xmlsoap-org:ws:2005:04:discovery</a:To>'
        '</s:Header>'
        '<s:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></s:Body>'
        '</s:Envelope>' % str(_uuid.uuid4())
    )
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("", 0))
        sock.settimeout(timeout)
        sock.sendto(msg.encode("utf-8"), ("239.255.255.250", 3702))
        found = []
        seen = set()
        end = time.time() + timeout
        while time.time() < end:
            try:
                data, addr = sock.recvfrom(65535)
            except socket.timeout:
                break
            except OSError:
                break
            ip = addr[0]
            if ip in seen:
                continue
            xaddrs = []
            try:
                root = ET.fromstring(data.decode("utf-8", "ignore"))
                for e in _onvif_find_all(root, "XAddrs"):
                    if e.text:
                        xaddrs = [x.strip() for x in e.text.split() if x.strip()]
                        break
            except Exception:
                xaddrs = []
            if xaddrs:
                seen.add(ip)
                found.append((ip, xaddrs[0]))
        return found
    finally:
        try:
            sock.close()
        except Exception:
            pass


def onvif_get_stream_uri(ip, port=80, user="", pwd="", timeout=8):
    """按标准流程获取首个 Profile 的 RTSP 地址。返回 (rtsp_url, model)。"""
    base = "http://%s:%s" % (ip, port or 80)
    device_paths = [
        "/onvif/device_service", "/onvif/Device", "/device_service",
        "/onvif/device", "/onvif/device_service/",
    ]
    device_url = None
    cap_xml = None
    last_err = ""
    for path in device_paths:
        url = base + path
        try:
            body = _onvif_envelope(
                '<tds:GetCapabilities><tds:Category>All</tds:Category></tds:GetCapabilities>',
                user, pwd)
            cap_xml = _onvif_soap_post(url, body, timeout)
            device_url = url
            break
        except Exception as e:
            last_err = str(e)
            continue
    if cap_xml is None:
        raise RuntimeError("无法连接 ONVIF 设备服务（%s）：%s" % (base, last_err))

    root = ET.fromstring(cap_xml)
    # 厂家 + 型号（可选，失败不影响取流）
    model = ""
    try:
        info_body = _onvif_envelope("<tds:GetDeviceInformation/>", user, pwd)
        info_xml = _onvif_soap_post(device_url, info_body, timeout)
        iroot = ET.fromstring(info_xml)
        _mfr = _onvif_find_first(iroot, "Manufacturer")
        _mdl = _onvif_find_first(iroot, "Model")
        _parts = []
        if _mfr is not None and (_mfr.text or "").strip():
            _parts.append(_mfr.text.strip())
        if _mdl is not None and (_mdl.text or "").strip():
            _parts.append(_mdl.text.strip())
        model = " ".join(_parts)
    except Exception:
        model = ""

    # 找 Media 服务地址（优先 Media，其次 Media2）
    media_url = ""
    for media_tag in ("Media", "Media2"):
        for e in root.iter():
            if _onvif_localname(e.tag) == media_tag:
                x = _onvif_find_first(e, "XAddr")
                if x is not None and x.text and x.text.strip():
                    media_url = x.text.strip()
                    break
        if media_url:
            break
    if not media_url:
        # 兜底：常见 media 路径
        media_url = base + "/onvif/media_service"

    # GetProfiles
    prof_body = _onvif_envelope("<trt:GetProfiles/>", user, pwd)
    prof_xml = _onvif_soap_post(media_url, prof_body, timeout)
    proot = ET.fromstring(prof_xml)
    token = ""
    for e in proot.iter():
        if _onvif_localname(e.tag) == "Profiles":
            t = e.get("token")
            if t:
                token = t
                break
    if not token:
        raise RuntimeError("未获取到媒体 Profile（可能账号无权限或设备不支持 ONVIF 媒体服务）。")

    # GetStreamUri（RTP-Unicast / RTSP）
    stream_inner = (
        '<trt:GetStreamUri>'
        '<trt:StreamSetup>'
        '<tt:Stream>RTP-Unicast</tt:Stream>'
        '<tt:Transport><tt:Protocol>RTSP</tt:Protocol></tt:Transport>'
        '</trt:StreamSetup>'
        '<trt:ProfileToken>%s</trt:ProfileToken>'
        '</trt:GetStreamUri>' % token
    )
    uri_xml = _onvif_soap_post(media_url, _onvif_envelope(stream_inner, user, pwd), timeout)
    uroot = ET.fromstring(uri_xml)
    uri_el = _onvif_find_first(uroot, "Uri")
    if uri_el is None or not (uri_el.text or "").strip():
        raise RuntimeError("设备未返回 RTSP 流地址。")
    rtsp = uri_el.text.strip()

    # 若 ONVIF 返回的是不带凭据的地址，且提供了账号密码，则注入
    if user and "://" in rtsp and "@" not in rtsp.split("://", 1)[1].split("/", 1)[0]:
        from urllib.parse import quote
        scheme, rest = rtsp.split("://", 1)
        rtsp = "%s://%s:%s@%s" % (
            scheme, quote(user, safe=""), quote(pwd or "", safe=""), rest)
    return rtsp, model


# ----------------------------------------------------------------------------
# ONVIF 控制扩展：能力探测 / 云台 PTZ / 成像（夜视、抗闪烁）
# ----------------------------------------------------------------------------
_ONVIF_SCHEMA = "http://www.onvif.org/ver10/schema"


def _onvif_service_xaddrs(cap_xml):
    """从 GetCapabilities 响应提取各服务 XAddr。"""
    result = {}
    try:
        root = ET.fromstring(cap_xml)
        wanted = ("Media", "Media2", "PTZ", "Imaging", "Events",
                  "Recording", "Replay", "DeviceIO")
        for e in root.iter():
            name = _onvif_localname(e.tag)
            if name in wanted and name not in result:
                for c in list(e):
                    if _onvif_localname(c.tag) == "XAddr" and c.text and c.text.strip():
                        result[name] = c.text.strip()
                        break
    except Exception:
        pass
    return result


def onvif_probe(device_url, user="", pwd="", timeout=6):
    """综合探测：服务地址、设备信息、首个 Profile 的 token / 视频源 / PTZ 配置。"""
    out = {
        "device_url": device_url, "services": {},
        "manufacturer": "", "model": "",
        "profile_token": "", "video_source_token": "", "ptz_token": "",
        "ptz_xaddr": "", "imaging_xaddr": "", "events_xaddr": "",
        "recording_xaddr": "", "replay_xaddr": "",
    }
    cap_xml = _onvif_soap_post(
        device_url,
        _onvif_envelope(
            '<tds:GetCapabilities><tds:Category>All</tds:Category></tds:GetCapabilities>',
            user, pwd), timeout)
    svcs = _onvif_service_xaddrs(cap_xml)
    out["services"] = svcs
    for k in ("PTZ", "Imaging", "Events", "Recording", "Replay"):
        out[k.lower() + "_xaddr"] = svcs.get(k, "")

    try:
        info_xml = _onvif_soap_post(
            device_url,
            _onvif_envelope("<tds:GetDeviceInformation/>", user, pwd), timeout)
        iroot = ET.fromstring(info_xml)
        for key, tag in (("manufacturer", "Manufacturer"), ("model", "Model")):
            el = _onvif_find_first(iroot, tag)
            if el is not None and el.text:
                out[key] = el.text.strip()
    except Exception:
        pass

    media_url = svcs.get("Media") or svcs.get("Media2")
    if media_url:
        try:
            prof_xml = _onvif_soap_post(
                media_url,
                _onvif_envelope("<trt:GetProfiles/>", user, pwd), timeout)
            proot = ET.fromstring(prof_xml)
            for e in proot.iter():
                if _onvif_localname(e.tag) == "Profiles":
                    out["profile_token"] = e.get("token") or ""
                    for c in e.iter():
                        ln = _onvif_localname(c.tag)
                        if ln == "VideoSourceConfiguration" and c.get("token"):
                            cfg_tok = c.get("token")
                            # 成像接口需要物理视频源 token：优先 SourceToken，
                            # 部分固件 SourceToken 与配置 token 相同。
                            src_tok = ""
                            for sub in c.iter():
                                if _onvif_localname(sub.tag) == "SourceToken" and (sub.text or "").strip():
                                    src_tok = sub.text.strip()
                                    break
                            out["video_source_token"] = src_tok or cfg_tok
                        elif ln == "PTZConfiguration" and c.get("token"):
                            out["ptz_token"] = c.get("token")
                    break
        except Exception:
            pass

        # 兜底：部分固件 Profile 里没有 SourceToken，用 GetVideoSources 取物理源
        if not out["video_source_token"]:
            try:
                vs_xml = _onvif_soap_post(
                    media_url,
                    _onvif_envelope("<trt:GetVideoSources/>", user, pwd), timeout)
                vr = ET.fromstring(vs_xml)
                for ve in vr.iter():
                    if _onvif_localname(ve.tag) == "VideoSource" and ve.get("token"):
                        out["video_source_token"] = ve.get("token")
                        break
            except Exception:
                pass
    return out


def onvif_ptz_move(ptz_url, profile_token, pan, tilt, zoom, user="", pwd="", timeout=4):
    """连续移动：pan/tilt/zoom 取值 -1~1；调用后设备持续运动，需再调 stop。"""
    inner = (
        '<tptz:ContinuousMove xmlns:tptz="http://www.onvif.org/ver20/ptz/wsdl">'
        '<tptz:ProfileToken>%s</tptz:ProfileToken>'
        '<tptz:Velocity>'
        '<tt:PanTilt x="%.3f" y="%.3f"/>'
        '<tt:Zoom x="%.3f"/>'
        '</tptz:Velocity></tptz:ContinuousMove>'
    ) % (profile_token, pan, tilt, zoom)
    return _onvif_soap_post(ptz_url, _onvif_envelope(inner, user, pwd), timeout)


def onvif_ptz_stop(ptz_url, profile_token, user="", pwd="", timeout=4):
    inner = (
        '<tptz:Stop xmlns:tptz="http://www.onvif.org/ver20/ptz/wsdl">'
        '<tptz:ProfileToken>%s</tptz:ProfileToken>'
        '<tptz:PanTilt>true</tptz:PanTilt><tptz:Zoom>true</tptz:Zoom>'
        '</tptz:Stop>' % profile_token)
    return _onvif_soap_post(ptz_url, _onvif_envelope(inner, user, pwd), timeout)


def onvif_imaging_get(imaging_url, video_token, user="", pwd="", timeout=5):
    inner = (
        '<timg:GetImagingSettings xmlns:timg="http://www.onvif.org/ver20/imaging/wsdl">'
        '<timg:VideoSourceToken>%s</timg:VideoSourceToken>'
        '</timg:GetImagingSettings>' % video_token)
    xml = _onvif_soap_post(imaging_url, _onvif_envelope(inner, user, pwd), timeout)
    root = ET.fromstring(xml)
    return _onvif_find_first(root, "ImagingSettings")


def imaging_apply(settings, ircut=None, flicker=None):
    """在原 ImagingSettings 上修改红外滤光/抗闪烁，返回 (ok, element_or_msg)。"""
    import copy
    s = copy.deepcopy(settings)
    if ircut:
        el = None
        for c in list(s):
            if _onvif_localname(c.tag) == "IrCutFilter":
                el = c
                break
        if el is None:
            el = ET.SubElement(s, "{%s}IrCutFilter" % _ONVIF_SCHEMA)
        el.text = ircut
    if flicker:
        exp = None
        for c in list(s):
            if _onvif_localname(c.tag) == "Exposure":
                exp = c
                break
        if exp is None:
            return False, "设备未提供曝光(Exposure)设置，无法切换抗闪烁。"
        fl = None
        for c in list(exp):
            if _onvif_localname(c.tag) == "Flicker":
                fl = c
                break
        if fl is None:
            fl = ET.SubElement(exp, "{%s}Flicker" % _ONVIF_SCHEMA)
        fl.text = flicker
    return True, s


def onvif_imaging_set(imaging_url, video_token, settings_element, user="", pwd="", timeout=5):
    body_xml = ET.tostring(settings_element, encoding="unicode")
    inner = (
        '<timg:SetImagingSettings xmlns:timg="http://www.onvif.org/ver20/imaging/wsdl">'
        '<timg:VideoSourceToken>%s</timg:VideoSourceToken>'
        '%s'
        '<timg:ForcePersistence>true</timg:ForcePersistence>'
        '</timg:SetImagingSettings>' % (video_token, body_xml))
    return _onvif_soap_post(imaging_url, _onvif_envelope(inner, user, pwd), timeout)


# ---- ONVIF 事件订阅（移动侦测报警等，通用只读能力）----
def onvif_event_subscribe(events_url, user="", pwd="", timeout=8, duration=120):
    """创建 PullPoint 订阅，返回订阅引用地址（后续 PullMessages 发到该地址）。"""
    inner = (
        '<tev:CreatePullPointSubscription '
        'xmlns:tev="http://www.onvif.org/ver10/events/wsdl">'
        '<tev:InitialTerminationTime>PT%dS</tev:InitialTerminationTime>'
        '</tev:CreatePullPointSubscription>' % duration)
    xml = _onvif_soap_post(events_url, _onvif_envelope(inner, user, pwd), timeout)
    root = ET.fromstring(xml)
    addr = ""
    for e in root.iter():
        if _onvif_localname(e.tag) == "Address" and (e.text or "").strip():
            addr = e.text.strip()
            break
    if not addr:
        raise RuntimeError("设备未返回事件订阅地址")
    return addr


def onvif_event_pull(sub_url, user="", pwd="", timeout=25, limit=10):
    """长轮询拉取事件，返回 [(topic, state)]；state 为 True/False/None。"""
    inner = (
        '<tev:PullMessages xmlns:tev="http://www.onvif.org/ver10/events/wsdl">'
        '<tev:Timeout>PT%dS</tev:Timeout><tev:MessageLimit>%d</tev:MessageLimit>'
        '</tev:PullMessages>' % (timeout, limit))
    xml = _onvif_soap_post(sub_url, _onvif_envelope(inner, user, pwd), timeout + 6)
    root = ET.fromstring(xml)
    out = []
    for nm in root.iter():
        if _onvif_localname(nm.tag) != "NotificationMessage":
            continue
        topic, state = "", None
        for c in nm.iter():
            ln = _onvif_localname(c.tag)
            if ln == "Topic" and (c.text or "").strip():
                topic = c.text.strip()
            elif ln == "State" and (c.text or "").strip():
                v = c.text.strip().lower()
                if v in ("true", "1", "on"):
                    state = True
                elif v in ("false", "0", "off"):
                    state = False
        if topic:
            out.append((topic, state))
    return out


def onvif_event_unsubscribe(sub_url, user="", pwd="", timeout=5):
    inner = ('<tev:Unsubscribe '
             'xmlns:tev="http://www.onvif.org/ver10/events/wsdl"/>')
    try:
        _onvif_soap_post(sub_url, _onvif_envelope(inner, user, pwd), timeout)
    except Exception:
        pass


# ----------------------------------------------------------------------------
# 厂商私有控制协议（HTTP Digest）：海康 ISAPI / 大华 CGI
# 当标准 ONVIF 未开放某项能力（抗闪烁、移动侦测、追踪、回放等）时作为后备。
# 策略：先 GET 原配置，按本地名匹配字段并只改目标值，再原样 PUT/SET 写回；
# 不同固件字段/路径有差异，找不到字段时明确返回“不支持/需适配”，不伪造成功。
# ----------------------------------------------------------------------------

def _digest_uri(url):
    from urllib.parse import urlparse
    u = urlparse(url)
    return u.path + (("?" + u.query) if u.query else "")


def http_digest_request(method, url, user="", pwd="", body=None,
                        ctype="application/xml", timeout=6):
    """带 Digest 认证的 HTTP 请求；遇到 401 按 WWW-Authenticate 重试一次。
    返回 (status, text, headers)。"""
    import urllib.request
    import urllib.error
    import hashlib
    import os as _os
    from urllib.parse import urlparse

    def _once(auth=None):
        data = body.encode("utf-8") if isinstance(body, str) else body
        req = urllib.request.Request(url, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", ctype)
        if auth:
            req.add_header("Authorization", auth)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read().decode("utf-8", "ignore"), dict(r.headers)
        except urllib.error.HTTPError as e:
            try:
                txt = e.read().decode("utf-8", "ignore")
            except Exception:
                txt = ""
            return e.code, txt, dict(e.headers)

    st, txt, hdr = _once()
    if st == 401 and user:
        chal = hdr.get("WWW-Authenticate") or hdr.get("Www-Authenticate") or ""
        if "digest" in chal.lower():
            params = dict(re.findall(r'(\w+)="([^"]*)"', chal))
            realm = params.get("realm", "")
            nonce = params.get("nonce", "")
            qop = (params.get("qop", "") or "").lower()
            opaque = params.get("opaque", "")
            nc = "00000001"
            cnonce = hashlib.md5(_os.urandom(16)).hexdigest()
            ha1 = hashlib.md5(("%s:%s:%s" % (user, realm, pwd or "")).encode()).hexdigest()
            ha2 = hashlib.md5(("%s:%s" % (method, _digest_uri(url))).encode()).hexdigest()
            if "auth" in qop:
                resp = hashlib.md5(
                    ("%s:%s:%s:%s:%s:%s" % (ha1, nonce, nc, cnonce, "auth", ha2)
                     ).encode()).hexdigest()
                auth = ('Digest username="%s", realm="%s", nonce="%s", uri="%s", '
                        'qop=auth, nc=%s, cnonce="%s", response="%s"%s'
                        % (user, realm, nonce, _digest_uri(url), nc, cnonce, resp,
                           (', opaque="%s"' % opaque) if opaque else ""))
            else:
                resp = hashlib.md5(
                    ("%s:%s:%s" % (ha1, nonce, ha2)).encode()).hexdigest()
                auth = ('Digest username="%s", realm="%s", nonce="%s", uri="%s", '
                        'response="%s"%s'
                        % (user, realm, nonce, _digest_uri(url), resp,
                           (', opaque="%s"' % opaque) if opaque else ""))
            st, txt, hdr = _once(auth)
    return st, txt, hdr


def _xml_find_local(root, names):
    names = set(names)
    for e in root.iter():
        if _onvif_localname(e.tag) in names:
            return e
    return None


def _xml_set_named(root, names, value):
    """在 root 内找第一个命中的叶子元素并写值；返回是否找到。"""
    el = _xml_find_local(root, names)
    if el is None:
        return False
    el.text = value
    return True


def _brand_from_info(manufacturer="", model="", ports=None, url=""):
    """按厂家/型号/端口/RTSP 路径推断控制协议。"""
    text = " ".join([manufacturer or "", model or "", url or ""]).lower()
    ports = ports or {}
    if "hikvision" in text or "海康" in text or 8000 in ports:
        return "hikvision"
    if "dahua" in text or "大华" in text or 37777 in ports:
        return "dahua"
    if "uniview" in text or "宇视" in text:
        return "uniview"
    if "tuya" in text or "涂鸦" in text:
        return "tuya"
    if "tp-link" in text or "tapo" in text or "mercury" in text or "水星" in text:
        return "tplink"
    return "onvif"


# ---- 海康 ISAPI ----
def hik_get_image(base, user, pwd, channel=1):
    url = "%s/ISAPI/Image/channels/%d" % (base.rstrip("/"), channel)
    st, txt, _h = http_digest_request("GET", url, user, pwd)
    if st != 200:
        return None, "HTTP %s" % st
    try:
        return ET.fromstring(txt), txt
    except Exception:
        return None, "返回不是 XML"


def hik_set_image_field(base, user, pwd, field_names, value, channel=1):
    root, raw = hik_get_image(base, user, pwd, channel)
    if root is None:
        return False, raw
    if not _xml_set_named(root, field_names, value):
        return False, "图像配置中未找到字段：%s（固件可能不支持）" % "、".join(field_names)
    body = ET.tostring(root, encoding="unicode")
    url = "%s/ISAPI/Image/channels/%d" % (base.rstrip("/"), channel)
    st, txt, _h = http_digest_request("PUT", url, user, pwd, body, "application/xml")
    if st == 200:
        return True, "已下发"
    return False, "HTTP %s %s" % (st, txt[:160])


def hik_set_motion(base, user, pwd, enable, channel=1):
    """海康移动侦测：优先 motionDetection，失败再试 Smart/FieldDetection。"""
    targets = [
        ("/ISAPI/System/Video/inputs/channels/%d/motionDetection" % channel,
         ("enabled", "Enabled")),
        ("/ISAPI/Smart/FieldDetection/%d" % channel, ("enabled", "Enabled")),
    ]
    last = "未找到移动侦测配置接口"
    for path, names in targets:
        url = base.rstrip("/") + path
        st, txt, _h = http_digest_request("GET", url, user, pwd)
        if st != 200:
            last = "HTTP %s" % st
            continue
        try:
            root = ET.fromstring(txt)
        except Exception:
            last = "返回不是 XML"
            continue
        if not _xml_set_named(root, names, "true" if enable else "false"):
            last = "未找到 enabled 开关"
            continue
        body = ET.tostring(root, encoding="unicode")
        st2, txt2, _h2 = http_digest_request("PUT", url, user, pwd, body, "application/xml")
        if st2 == 200:
            return True, "移动侦测已%s" % ("开启" if enable else "关闭")
        last = "HTTP %s %s" % (st2, txt2[:120])
    return False, last


# ---- 大华 CGI（key=value 文本协议）----
def dahua_get_config(base, user, pwd, name):
    url = "%s/cgi-bin/configManager.cgi?action=getConfig&name=%s" % (
        base.rstrip("/"), name)
    st, txt, _h = http_digest_request("GET", url, user, pwd)
    return st, txt


def dahua_set_config(base, user, pwd, key, value):
    from urllib.parse import quote
    url = ("%s/cgi-bin/configManager.cgi?action=setConfig&%s=%s"
           % (base.rstrip("/"), quote(key, safe="[]._"), quote(str(value), safe="")))
    st, txt, _h = http_digest_request("GET", url, user, pwd)
    if st == 200 and ("OK" in txt or "ok" in txt):
        return True, "已下发"
    return False, "HTTP %s %s" % (st, txt[:160])


def dahua_find_key(cfg_text, prefixes):
    """在 getConfig 文本里找目标 key（兼容 table. 等前缀），返回 (key, value)。"""
    for line in cfg_text.splitlines():
        line = line.strip()
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        kl = k.lower()
        for pre in prefixes:
            pl = pre.lower()
            if kl == pl or kl.endswith("." + pl) or kl.endswith(pl):
                return k, v.strip()
    return None, None


# ----------------------------------------------------------------------------
# 局域网摄像头自动发现
#   1) 枚举本机所在的私网 /24 网段；
#   2) 并发 TCP 探测摄像头常用端口（RTSP/海康/大华/雄迈/Web）；
#   3) 叠加 WS-Discovery(ONVIF) 多播结果；
#   4) 合并去重，按“摄像头特征置信度”排序。
# 全程只读探测，不修改设备、不需要摄像头密码（取流时才需要）。
# ----------------------------------------------------------------------------

# 端口 -> (服务名, 是否摄像头高置信特征)
_CAM_PORT_MAP = {
    554: ("RTSP 视频流", True),
    8554: ("RTSP 视频流", True),
    8000: ("海康威视", True),
    37777: ("大华", True),
    34567: ("雄迈/XMEye", True),
    8899: ("通用摄像头服务", True),
    80: ("Web 管理", False),
    8080: ("Web 管理", False),
    8081: ("Web 管理", False),
}
_CAM_HIGH_PORTS = {p for p, (_n, high) in _CAM_PORT_MAP.items() if high}


def _is_private_ipv4(ip):
    try:
        a, b = int(ip.split(".")[0]), int(ip.split(".")[1])
    except Exception:
        return False
    return a == 10 or (a == 192 and b == 168) or (a == 172 and 16 <= b <= 31)


def local_ipv4_networks():
    """返回本机所在私网 /24 网段列表 [(本机IP, 网段前三段)]，去重。"""
    import socket
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            ips.add(s.getsockname()[0])
        finally:
            s.close()
    except Exception:
        pass
    try:
        for info in socket.gethostbyname_ex(socket.gethostname())[2]:
            if ":" not in info:
                ips.add(info)
    except Exception:
        pass
    nets = []
    seen = set()
    for ip in ips:
        if not _is_private_ipv4(ip):
            continue
        parts = ip.split(".")
        if len(parts) != 4:
            continue
        base = ".".join(parts[:3])
        if base not in seen:
            seen.add(base)
            nets.append((ip, base))
    return nets


def _tcp_port_open(ip, port, timeout=0.35):
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((ip, port))
        return True
    except Exception:
        return False
    finally:
        try:
            s.close()
        except Exception:
            pass


def _ip_to_int(ip):
    try:
        return sum(int(x) << (8 * (3 - i)) for i, x in enumerate(ip.split(".")))
    except Exception:
        return 0


def _onvif_xaddr_port(xaddr):
    import re
    try:
        m = re.search(r"https?://[^/]+?:(\d+)", xaddr or "")
        if m:
            return int(m.group(1))
    except Exception:
        pass
    return 80


def _cam_kind_text(ports, onvif_xaddr):
    tags = []
    if onvif_xaddr:
        tags.append("ONVIF")
    if 554 in ports or 8554 in ports:
        tags.append("RTSP 视频")
    if 8000 in ports:
        tags.append("海康威视")
    if 37777 in ports:
        tags.append("大华")
    if 34567 in ports:
        tags.append("雄迈/XMEye")
    if 8899 in ports:
        tags.append("通用摄像头")
    web = [p for p in ports if p in (80, 8080, 8081)]
    if web:
        tags.append("Web 管理(%s)" % ",".join(str(p) for p in web))
    if not tags:
        tags.append("网络设备")
    return " · ".join(tags)


def rtsp_template_for_ip(ip, ports):
    """根据开放端口推测品牌，返回不带凭据的标准 RTSP 路径（账号密码由界面字段注入）。"""
    rtsp_port = 554 if 554 in ports else (8554 if 8554 in ports else 554)
    if 8000 in ports:
        return "rtsp://%s:%d/Streaming/Channels/101" % (ip, rtsp_port)
    if 37777 in ports:
        return "rtsp://%s:%d/cam/realmonitor?channel=1&subtype=0" % (ip, rtsp_port)
    if 34567 in ports or 8899 in ports:
        return "rtsp://%s:%d/h264/ch1/main/av_stream" % (ip, rtsp_port)
    return "rtsp://%s:%d/" % (ip, rtsp_port)


def scan_lan_cameras(progress=None, timeout=0.35, onvif_timeout=2.5):
    """扫描本机所有私网 /24。

    progress(done, total) 可选回调（在后台线程触发，UI 需自行 after 调度）。
    返回 (nets, rows)；row 字段：ip/ports(dict)/onvif(xaddr或"")/kind/high/rtsp。
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    nets = local_ipv4_networks()
    onvif_map = {}

    def _run_onvif():
        try:
            for ip, xaddr in onvif_discover(onvif_timeout):
                onvif_map[ip] = xaddr
        except Exception:
            pass

    onvif_thread = threading.Thread(target=_run_onvif, daemon=True)
    onvif_thread.start()

    hosts = []
    for _local_ip, base in nets:
        for i in range(1, 255):
            hosts.append("%s.%d" % (base, i))
    total = len(hosts)
    found = {}
    done = 0

    def _probe(ip):
        open_ports = {}
        for port, (_name, _high) in _CAM_PORT_MAP.items():
            if _tcp_port_open(ip, port, timeout):
                open_ports[port] = _name
        return ip, open_ports

    if total:
        with ThreadPoolExecutor(max_workers=256) as ex:
            futures = [ex.submit(_probe, ip) for ip in hosts]
            for fut in as_completed(futures):
                try:
                    ip, ports = fut.result()
                except Exception:
                    ip, ports = None, {}
                done += 1
                if ip and ports:
                    found[ip] = ports
                if progress and (done % 10 == 0 or done == total):
                    try:
                        progress(done, total)
                    except Exception:
                        pass

    onvif_thread.join(timeout=onvif_timeout + 1.0)
    for ip, xaddr in onvif_map.items():
        found.setdefault(ip, {})

    rows = []
    for ip, ports in found.items():
        xaddr = onvif_map.get(ip, "")
        high = bool(xaddr) or any(p in _CAM_HIGH_PORTS for p in ports)
        rows.append({
            "ip": ip,
            "ports": ports,
            "onvif": xaddr,
            "onvif_port": _onvif_xaddr_port(xaddr) if xaddr else 0,
            "kind": _cam_kind_text(ports, xaddr),
            "high": high,
            "rtsp": rtsp_template_for_ip(ip, ports),
        })
    # 高置信（ONVIF/RTSP/品牌端口）优先，其次按 IP 数值
    rows.sort(key=lambda r: (not r["high"], not r["onvif"],
                             554 not in r["ports"], _ip_to_int(r["ip"])))
    return [b for _ip, b in nets], rows


# ----------------------------------------------------------------------------
# 网络摄像头抓取（电脑侧直接拉流，不依赖安卓设备）
# 支持两类主流协议：
#   1) RTSP（安防摄像头，rtsp://user:pass@ip:554/...，TCP/UDP）
#   2) HTTP 视频流（MJPEG 快照流 / HLS(.m3u8) / HTTP-FLV 等）
# 预览用 OpenCV(FFmpeg) 解码，抓拍存 JPG，录像用临时英文路径写入后移动到中文目录。
# ----------------------------------------------------------------------------
class NetCamWindow(tk.Toplevel):
    # 常见摄像头取流地址模板。
    # IP/端口需按实际修改；用户名/密码不用写进地址，在上方输入框填写后连接时自动注入。
    # 绝大多数支持 ONVIF 的机型，优先用“扫描局域网摄像头 / ONVIF 手动获取”自动得到精确地址。
    TEMPLATES = [
        ("海康威视 · 主码流", "rtsp://IP:554/Streaming/Channels/101"),
        ("海康威视 · 子码流", "rtsp://IP:554/Streaming/Channels/102"),
        ("海康旧固件 · 主码流", "rtsp://IP:554/h264/ch1/main/av_stream"),
        ("海康旧固件 · 子码流", "rtsp://IP:554/h264/ch1/sub/av_stream"),
        ("萤石 EZVIZ · 主码流", "rtsp://IP:554/Streaming/Channels/101"),
        ("萤石 EZVIZ · 子码流", "rtsp://IP:554/Streaming/Channels/102"),
        ("大华 · 主码流", "rtsp://IP:554/cam/realmonitor?channel=1&subtype=0"),
        ("大华 · 子码流", "rtsp://IP:554/cam/realmonitor?channel=1&subtype=1"),
        ("乐橙 Imou · 主码流", "rtsp://IP:554/cam/realmonitor?channel=1&subtype=0"),
        ("乐橙 Imou · 子码流", "rtsp://IP:554/cam/realmonitor?channel=1&subtype=1"),
        ("宇视 Uniview · 主码流", "rtsp://IP:554/media/video1"),
        ("宇视 Uniview · 子码流", "rtsp://IP:554/media/video2"),
        ("雄迈 XM/通用方案 · 主码流", "rtsp://IP:554/h264/ch1/main/av_stream"),
        ("雄迈 XM/通用方案 · 子码流", "rtsp://IP:554/h264/ch1/sub/av_stream"),
        ("TP-LINK/水星/迅捷 · 主码流", "rtsp://IP:554/stream1"),
        ("TP-LINK/水星/迅捷 · 子码流", "rtsp://IP:554/stream2"),
        ("Reolink · 主码流", "rtsp://IP:554/h264Preview_01_main"),
        ("Reolink · 子码流", "rtsp://IP:554/h264Preview_01_sub"),
        ("Foscam · 主码流", "rtsp://IP:554/videoMain"),
        ("Foscam · 子码流", "rtsp://IP:554/videoSub"),
        ("Vivotek 晶睿 · 主码流", "rtsp://IP:554/live.sdp"),
        ("Vivotek 晶睿 · 子码流", "rtsp://IP:554/live2.sdp"),
        ("Axis 安讯士 · 主码流", "rtsp://IP:554/axis-media/media.amp?videocodec=h264"),
        ("华为好望/SDC · 主码流", "rtsp://IP:554/LiveMedia/ch1/Media1"),
        ("华为好望/SDC · 子码流", "rtsp://IP:554/LiveMedia/ch1/Media2"),
        ("HTTP-MJPEG 快照流", "http://IP:端口/video.cgi"),
        ("HLS 直播流", "http://IP:端口/live/index.m3u8"),
        ("ℹ️ 小米/360/小蚁等消费级说明", ""),
    ]
    BRAND_NOTE = (
        "部分消费级摄像头默认不开放标准 RTSP/ONVIF，无法直接用本软件拉流：\n\n"
        "· 小米/米家、360、小蚁、华为家用等：多为私有云协议，官方一般不提供本地 RTSP；"
        "需先在设备设置里开启 RTSP/ONVIF（若该型号支持），或借助第三方固件，否则只能用厂商 App。\n"
        "· 萤石、乐橙、TP-LINK 家用机型：需先在官方 App 或网页设置中开启“RTSP/ONVIF”；"
        "萤石部分新固件默认关闭，密码常为机身标签上的 6 位验证码。\n"
        "· 双目/多镜头机型：通道号、码流编号可能不同（如 TP-LINK 双目为 /stream1&channel=1）。\n\n"
        "通用建议：优先点“扫描局域网摄像头”或“ONVIF 手动获取”，由设备自动返回准确地址，"
        "无需手动选择模板；若仍失败，可用 VLC 先验证该 RTSP 地址与账号密码。"
    )
    TRANSPORTS = ["自动识别", "RTSP / TCP（稳定低延迟）", "RTSP / UDP", "HTTP / MJPEG / HLS"]

    def __init__(self, master):
        super().__init__(master)
        self.app = master
        self.title("网络摄像头抓取（RTSP / HTTP）")
        self.geometry("1080x780")
        self.minsize(860, 680)
        self.configure(bg="#dde5ee")

        self.cap = None
        self.reader = None
        self.running = False
        self._lock = threading.Lock()
        self.latest = None
        self.tick_job = None
        self.tk_img = None
        self.frame_w = 0
        self.frame_h = 0
        self.stream_fps = 0.0
        self.shown_frames = 0
        self._fps_t0 = time.time()
        self._fps_n = 0
        self._stat_job = None

        self.writer = None
        self.recording = False
        self._rec_tmp = ""
        self._rec_start = 0.0
        self._finalize_rec = False
        self._rec_w = 0
        self._rec_h = 0

        # 画面显示变换（仅影响预览与抓拍，不影响原始拉流）
        self.rotate_deg = 0
        self.zoom = 1.0
        # ONVIF 控制
        self.onvif_info = None
        self._onvif_probing = False
        self._onvif_device_url = ""
        # 移动报警事件监听
        self.motion_listening = False
        self.motion_sub_url = ""
        self.motion_thread = None
        self.motion_alert_count = 0
        self._motion_last_ts = 0.0
        # 音频监听（RTSP 音频轨 -> ffmpeg 解码 -> 本地扬声器）
        self.audio_listening = False
        self._audio_proc = None
        self._audio_stream = None
        self._audio_q = None
        self._audio_thread = None
        # ADB 按住对讲（借主板上的涂鸦 App 完成双向语音，音频走厂商 P2P/云）
        self.talking = False
        self._talk_token = 0
        self._talk_down_ev = None
        self._talk_xy = None
        self._talk_coord_ts = 0.0

        cfg = getattr(self.app, "cfg", {}) or {}
        self.history = [u for u in (cfg.get("netcam_history") or []) if u]
        # 摄像头通道列表（类似录像机通道）：名称/地址/账号/独立录像目录/ONVIF/IP
        self.devices = []
        for d in (cfg.get("netcam_devices") or []):
            if isinstance(d, dict) and d.get("url"):
                self.devices.append({
                    "name": str(d.get("name") or "").strip(),
                    "url": str(d.get("url") or "").strip(),
                    "user": str(d.get("user") or ""),
                    "pwd": str(d.get("pwd") or ""),
                    "dir": str(d.get("dir") or "").strip(),
                    "onvif": str(d.get("onvif") or "").strip(),
                    "ip": str(d.get("ip") or "").strip(),
                })
        self._cur_dev_idx = -1
        self._cur_dev_name = ""
        self._loaded_url = ""
        self.save_dir = cfg.get("netcam_save_dir") or os.path.join(
            SHOT_DIR_DEFAULT, "网络摄像头")
        try:
            os.makedirs(self.save_dir, exist_ok=True)
        except Exception:
            pass

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(200, self._tick)
        self.after(500, self._stat_tick)
        self.log("就绪：选择协议、填入摄像头地址（或选模板），点“连接”。", "dim")

    # ---------------- UI ----------------
    def _build_ui(self):
        top = ttk.LabelFrame(self, text="流地址（RTSP / HTTP）", padding=(10, 8))
        top.pack(fill="x", padx=10, pady=(10, 6))

        r0 = ttk.Frame(top)
        r0.pack(fill="x", pady=(0, 6))
        ttk.Label(r0, text="我的摄像头").pack(side="left")
        self.dev_var = tk.StringVar()
        self.dev_cb = ttk.Combobox(r0, textvariable=self.dev_var, values=[],
                                   width=30, state="readonly")
        self.dev_cb.pack(side="left", padx=(4, 6))
        self.dev_cb.bind("<<ComboboxSelected>>", lambda e: self._on_device_pick())
        self.dev_cb.bind("<Button-3>", self._on_dev_cb_right)
        ttk.Button(r0, text="连接", command=self.connect_selected_device).pack(side="left")
        ttk.Button(r0, text="保存当前", command=self.save_current_device).pack(
            side="left", padx=4)
        ttk.Button(r0, text="管理…", command=self.open_device_manager).pack(side="left")
        ttk.Button(r0, text="删除", command=self.delete_selected_device).pack(
            side="left", padx=4)
        self._refresh_dev_cb()

        r1 = ttk.Frame(top)
        r1.pack(fill="x")
        ttk.Label(r1, text="协议").pack(side="left")
        self.transport_var = tk.StringVar(value=self.TRANSPORTS[0])
        self.transport_cb = ttk.Combobox(
            r1, textvariable=self.transport_var, values=self.TRANSPORTS,
            width=22, state="readonly")
        self.transport_cb.pack(side="left", padx=(4, 10))

        ttk.Label(r1, text="地址").pack(side="left")
        self.url_var = tk.StringVar()
        self.url_cb = ttk.Combobox(r1, textvariable=self.url_var,
                                   values=self.history, width=52)
        self.url_cb.pack(side="left", fill="x", expand=True, padx=4)
        self.url_cb.bind("<Return>", lambda e: self.connect())
        self.btn_conn = ttk.Button(r1, text="连接", command=self.connect)
        self.btn_conn.pack(side="left", padx=(4, 0))
        self.btn_disc = ttk.Button(r1, text="断开", command=self.disconnect,
                                   state="disabled")
        self.btn_disc.pack(side="left", padx=(4, 0))

        r2 = ttk.Frame(top)
        r2.pack(fill="x", pady=(6, 0))
        ttk.Label(r2, text="用户名").pack(side="left")
        self.user_var = tk.StringVar()
        ttk.Entry(r2, textvariable=self.user_var, width=14).pack(side="left", padx=(4, 8))
        ttk.Label(r2, text="密码").pack(side="left")
        self.pwd_var = tk.StringVar()
        ttk.Entry(r2, textvariable=self.pwd_var, width=14, show="*").pack(side="left", padx=(4, 8))
        ttk.Label(r2, text="（若地址已含 user:pass 可留空）",
                  foreground="#94a3b8").pack(side="left")

        r3 = ttk.Frame(top)
        r3.pack(fill="x", pady=(6, 0))
        ttk.Label(r3, text="常见模板").pack(side="left")
        self.tpl_var = tk.StringVar()
        tpl_names = [n for n, _ in self.TEMPLATES]
        self.tpl_cb = ttk.Combobox(r3, textvariable=self.tpl_var,
                                   values=tpl_names, width=28, state="readonly")
        self.tpl_cb.pack(side="left", padx=(4, 6))
        self.tpl_cb.bind("<<ComboboxSelected>>", self._apply_template)
        ttk.Label(r3, text="保存目录").pack(side="left", padx=(10, 0))
        self.dir_var = tk.StringVar(value=self.save_dir)
        ttk.Entry(r3, textvariable=self.dir_var, width=34).pack(
            side="left", fill="x", expand=True, padx=4)
        ttk.Button(r3, text="浏览…", command=self.choose_dir).pack(side="left")
        ttk.Button(r3, text="打开目录", command=self.open_dir).pack(side="left", padx=(4, 0))

        r4 = ttk.Frame(top)
        r4.pack(fill="x", pady=(6, 0))
        ttk.Button(r4, text="📡 扫描局域网摄像头",
                   command=self.open_lan_scan).pack(side="left")
        ttk.Button(r4, text="🔍 ONVIF 手动获取",
                   command=self.open_onvif_dialog).pack(side="left", padx=(6, 0))
        ttk.Label(r4, text="控制协议", foreground="#475569").pack(side="left", padx=(14, 3))
        self.proto_var = tk.StringVar(value="自动")
        self.proto_cb = ttk.Combobox(
            r4, textvariable=self.proto_var, width=14, state="readonly",
            values=["自动", "ONVIF", "海康ISAPI", "大华CGI", "私有云(需授权)"])
        self.proto_cb.pack(side="left")
        self.proto_cb.bind("<<ComboboxSelected>>", self._on_proto_change)
        ttk.Label(r4, text="（自动扫描+ONVIF；夜视/闪烁/侦测按所选协议下发）",
                  foreground="#94a3b8").pack(side="left", padx=8)

        # 视频区（控制全部悬浮在画面上，不弹独立窗口）
        vf = ttk.LabelFrame(self, text="实时画面", padding=6)
        vf.pack(fill="both", expand=True, padx=10, pady=(4, 6))
        self.video_wrap = tk.Frame(vf, bg="#0b1220")
        self.video_wrap.pack(fill="both", expand=True)
        self.video = tk.Label(self.video_wrap, bg="#0b1220", fg="#94a3b8",
                              text="未连接\n\n在上方填入视频流地址（rtsp:// 或 .mjpg/.m3u8）后点“连接”\n"
                                   "画面直接显示在本窗口，不会打开浏览器；\n"
                                   "注意：要填视频流地址，不是摄像头的管理网页地址",
                              font=("Microsoft YaHei UI", 11), justify="center")
        self.video.place(relx=0.5, rely=0.5, anchor="center")

        # 顶部状态条
        topbar = tk.Frame(self.video_wrap, bg="#111827", height=26)
        topbar.place(relx=0, rely=0, relwidth=1.0, anchor="nw")
        topbar.pack_propagate(False)
        self.status_var = tk.StringVar(value="状态：未连接")
        tk.Label(topbar, textvariable=self.status_var, bg="#111827", fg="#cbd5e1",
                 font=("Microsoft YaHei UI", 9), anchor="w").pack(
            side="left", padx=10)

        # 底部悬浮控制条
        bottom = tk.Frame(self.video_wrap, bg="#111827")
        bottom.place(relx=0.5, rely=1.0, anchor="s", y=-8)

        def mkbtn(parent, text, cmd, bg="#374151", fg="#f9fafb", width=None):
            b = tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg,
                           activebackground="#4b5563", activeforeground="#ffffff",
                           relief="flat", bd=0, font=("Microsoft YaHei UI", 9),
                           padx=8, pady=4, cursor="hand2",
                           disabledforeground="#9ca3af")
            if width:
                b.configure(width=width)
            return b

        self.btn_shot = mkbtn(bottom, "📷 抓拍", self.snapshot)
        self.btn_rec = mkbtn(bottom, "● 开始录像", self.toggle_record, bg="#16a34a")
        self.btn_rot = mkbtn(bottom, "🔄 旋转", self.rotate_frame)
        self.btn_zin = mkbtn(bottom, "放大", self.zoom_in)
        self.btn_zout = mkbtn(bottom, "缩小", self.zoom_out)
        self.btn_fit = mkbtn(bottom, "适应", self.zoom_fit)
        self.btn_ptz = mkbtn(bottom, "🎥 云台", self.toggle_ptz_panel)
        self.btn_night = mkbtn(bottom, "🌙 夜视", self.toggle_night_panel)
        self.btn_flicker = mkbtn(bottom, "⚡ 闪烁", self.toggle_flicker_panel)
        self.btn_audio = mkbtn(bottom, "🔊 监听", self.toggle_audio)
        self.btn_talk = mkbtn(bottom, "🎤 按住对讲", lambda: None)
        self.btn_talk.bind("<ButtonPress-1>", self._talk_press)
        self.btn_talk.bind("<ButtonRelease-1>", self._talk_release)
        self.btn_talk.bind("<Leave>", self._talk_release)
        self.btn_feat = mkbtn(bottom, "🛠 更多", self.toggle_feat_panel)
        for b in (self.btn_shot, self.btn_rec, self.btn_rot, self.btn_zin,
                  self.btn_zout, self.btn_fit, self.btn_ptz, self.btn_night,
                  self.btn_flicker, self.btn_audio, self.btn_talk, self.btn_feat):
            b.pack(side="left", padx=3)
            b.configure(state="disabled")

        # ---- 云台悬浮面板（右下角，默认隐藏）----
        self.ptz_panel = tk.Frame(self.video_wrap, bg="#1f2937", bd=1, relief="solid")
        tk.Label(self.ptz_panel, text="云台（按住方向转动，松开停止）",
                 bg="#1f2937", fg="#e5e7eb",
                 font=("Microsoft YaHei UI", 9)).grid(
            row=0, column=0, columnspan=3, pady=(8, 4), padx=10)
        pg = tk.Frame(self.ptz_panel, bg="#1f2937")
        pg.grid(row=1, column=0, padx=10)

        def dir_btn(text, r, c, pan=0.0, tilt=0.0):
            b = tk.Button(pg, text=text, width=4, height=1, bg="#374151", fg="#fff",
                          activebackground="#4b5563", relief="flat", bd=0,
                          font=("Microsoft YaHei UI", 11), cursor="hand2")
            b.grid(row=r, column=c, padx=3, pady=3)
            b.bind("<ButtonPress-1>", lambda e: self._ptz_send(pan, tilt, 0.0))
            b.bind("<ButtonRelease-1>", lambda e: self._ptz_stop())
            b.bind("<Leave>", lambda e: self._ptz_stop())

        dir_btn("↑", 0, 1, 0.0, 1.0)
        dir_btn("←", 1, 0, -1.0, 0.0)
        dir_btn("■", 1, 1)
        dir_btn("→", 1, 2, 1.0, 0.0)
        dir_btn("↓", 2, 1, 0.0, -1.0)

        zf = tk.Frame(self.ptz_panel, bg="#1f2937")
        zf.grid(row=2, column=0, pady=(6, 2))
        for txt, z in (("变焦＋", 1.0), ("变焦－", -1.0)):
            b = tk.Button(zf, text=txt, width=7, bg="#374151", fg="#fff",
                          activebackground="#4b5563", relief="flat", bd=0,
                          font=("Microsoft YaHei UI", 9), cursor="hand2")
            b.pack(side="left", padx=4)
            b.bind("<ButtonPress-1>", lambda e, zz=z: self._ptz_send(0, 0, zz))
            b.bind("<ButtonRelease-1>", lambda e: self._ptz_stop())
            b.bind("<Leave>", lambda e: self._ptz_stop())

        sf = tk.Frame(self.ptz_panel, bg="#1f2937")
        sf.grid(row=3, column=0, pady=(2, 10))
        tk.Label(sf, text="速度", bg="#1f2937", fg="#cbd5e1",
                 font=("Microsoft YaHei UI", 9)).pack(side="left")
        self._ptz_speed_var = tk.DoubleVar(value=0.5)
        ttk.Scale(sf, from_=0.1, to=1.0, variable=self._ptz_speed_var,
                  length=130).pack(side="left", padx=6)

        # ---- 夜视悬浮面板（左下角，默认隐藏）----
        self.night_panel = tk.Frame(self.video_wrap, bg="#1f2937", bd=1, relief="solid")
        tk.Label(self.night_panel, text="红外夜视 / 滤光片", bg="#1f2937", fg="#e5e7eb",
                 font=("Microsoft YaHei UI", 9, "bold")).pack(anchor="w", padx=10, pady=(8, 2))
        irf = tk.Frame(self.night_panel, bg="#1f2937")
        irf.pack(padx=8)
        for txt, val in (("自动", "AUTO"), ("白天", "ON"), ("夜视", "OFF")):
            tk.Button(irf, text=txt, width=6, bg="#374151", fg="#fff",
                      activebackground="#4b5563", relief="flat", bd=0,
                      font=("Microsoft YaHei UI", 9), cursor="hand2",
                      command=lambda v=val: self._imaging_apply(ircut=v)).pack(
                side="left", padx=3)
        self.img_status_var = tk.StringVar(value="")
        tk.Label(self.night_panel, textvariable=self.img_status_var, bg="#1f2937",
                 fg="#93c5fd", font=("Microsoft YaHei UI", 8), wraplength=260,
                 justify="left").pack(anchor="w", padx=10, pady=(6, 10))

        # ---- 抗闪烁悬浮面板（左下角，默认隐藏）----
        self.flicker_panel = tk.Frame(self.video_wrap, bg="#1f2937", bd=1, relief="solid")
        tk.Label(self.flicker_panel, text="抗闪烁（市电频率）", bg="#1f2937", fg="#e5e7eb",
                 font=("Microsoft YaHei UI", 9, "bold")).pack(anchor="w", padx=10, pady=(8, 2))
        ff = tk.Frame(self.flicker_panel, bg="#1f2937")
        ff.pack(padx=8)
        for txt, val in (("50Hz", "50Hz"), ("60Hz", "60Hz"), ("关闭", "Off")):
            tk.Button(ff, text=txt, width=6, bg="#374151", fg="#fff",
                      activebackground="#4b5563", relief="flat", bd=0,
                      font=("Microsoft YaHei UI", 9), cursor="hand2",
                      command=lambda v=val: self._imaging_apply(flicker=v)).pack(
                side="left", padx=3)
        tk.Label(self.flicker_panel, textvariable=self.img_status_var, bg="#1f2937",
                 fg="#93c5fd", font=("Microsoft YaHei UI", 8), wraplength=260,
                 justify="left").pack(anchor="w", padx=10, pady=(6, 10))

        # ---- 更多功能悬浮面板（左下角，默认隐藏）----
        self.feat_panel = tk.Frame(self.video_wrap, bg="#1f2937", bd=1, relief="solid")
        bf = tk.Frame(self.feat_panel, bg="#1f2937")
        bf.pack(fill="x", padx=8, pady=(8, 4))
        for txt, cmd in (
                ("检测服务", lambda: self._feat_probe(self.feat_log)),
                ("移动侦测", lambda: self._feat_motion(self.feat_log)),
                ("移动追踪", lambda: self._feat_track(self.feat_log)),
                ("TF回放", lambda: self._feat_playback(self.feat_log))):
            btn = tk.Button(bf, text=txt, bg="#374151", fg="#fff",
                             activebackground="#4b5563",
                             relief="flat", bd=0, font=("Microsoft YaHei UI", 9),
                             cursor="hand2", command=cmd)
            btn.pack(side="left", padx=3)
            if txt == "移动侦测":
                self.btn_motion = btn
        self.feat_log = tk.Text(self.feat_panel, height=7, width=52, bg="#0b1220",
                                fg="#cbd5e1", font=("Consolas", 8), relief="flat",
                                padx=6, pady=4)
        self.feat_log.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        logf = ttk.LabelFrame(self, text="日志", padding=6)
        logf.pack(fill="x", padx=10, pady=(4, 10))
        self.logbox = tk.Text(logf, height=6, bg="#eef2f7", fg="#334155",
                              font=("Consolas", 9), relief="flat", padx=6, pady=4)
        self.logbox.pack(fill="x")
        self.logbox.configure(state="disabled")

    def _apply_template(self, _evt=None):
        name = self.tpl_var.get()
        for n, url in self.TEMPLATES:
            if n == name:
                if not url:
                    messagebox.showinfo("品牌支持说明", self.BRAND_NOTE, parent=self)
                    return
                self.url_var.set(url)
                self.log("已填入模板：%s。请把 IP（端口非 554 时一并修改）改成实际值；"
                         "账号密码在上方填写，连接时自动带入。" % n, "dim")
                break

    def open_onvif_dialog(self):
        dlg = tk.Toplevel(self)
        dlg.title("ONVIF 发现 / 获取 RTSP 地址")
        dlg.configure(bg="#dde5ee")
        dlg.geometry("620x430")
        dlg.minsize(560, 380)
        dlg.transient(self)
        dlg.grab_set()

        # 默认从当前地址解析 host
        default_ip = ""
        try:
            u = self.url_var.get().strip()
            if "://" in u:
                host = u.split("://", 1)[1].split("/", 1)[0]
                if "@" in host:
                    host = host.split("@", 1)[1]
                default_ip = host.split(":")[0]
        except Exception:
            pass

        box = ttk.Frame(dlg, padding=12)
        box.pack(fill="both", expand=True)

        ttk.Label(box, text="ONVIF 是摄像头的发现/管理标准，获取到的 RTSP 地址可直接连接。",
                  foreground="#475569", wraplength=580, justify="left").pack(anchor="w")

        f1 = ttk.Frame(box)
        f1.pack(fill="x", pady=(10, 0))
        ttk.Label(f1, text="设备 IP").pack(side="left")
        ip_var = tk.StringVar(value=default_ip)
        ip_cb = ttk.Combobox(f1, textvariable=ip_var, width=20)
        ip_cb.pack(side="left", padx=(4, 8))
        ttk.Label(f1, text="端口").pack(side="left")
        port_var = tk.StringVar(value="80")
        ttk.Entry(f1, textvariable=port_var, width=7).pack(side="left", padx=(4, 8))
        btn_search = ttk.Button(f1, text="搜索局域网")
        btn_search.pack(side="left")

        f2 = ttk.Frame(box)
        f2.pack(fill="x", pady=(8, 0))
        ttk.Label(f2, text="用户名").pack(side="left")
        user_var = tk.StringVar(value=self.user_var.get())
        ttk.Entry(f2, textvariable=user_var, width=16).pack(side="left", padx=(4, 8))
        ttk.Label(f2, text="密码").pack(side="left")
        pwd_var = tk.StringVar(value=self.pwd_var.get())
        ttk.Entry(f2, textvariable=pwd_var, width=16, show="*").pack(side="left", padx=(4, 8))
        btn_get = ttk.Button(f2, text="获取 RTSP 地址")
        btn_get.pack(side="left")

        status_var = tk.StringVar(value="就绪：可手动填 IP 后获取，或先搜索局域网。")
        ttk.Label(box, textvariable=status_var, foreground="#475569",
                  wraplength=580, justify="left").pack(anchor="w", pady=(10, 4))

        f3 = ttk.LabelFrame(box, text="RTSP 地址", padding=8)
        f3.pack(fill="x")
        result_var = tk.StringVar()
        ttk.Entry(f3, textvariable=result_var).pack(fill="x")

        bar = ttk.Frame(box)
        bar.pack(fill="x", pady=(12, 0))

        def set_busy(busy, msg):
            state = "disabled" if busy else "normal"
            btn_search.configure(state=state)
            btn_get.configure(state=state)
            status_var.set(msg)

        def do_search():
            set_busy(True, "正在搜索局域网 ONVIF 设备（约 3 秒）…")
            def work():
                try:
                    devs = onvif_discover(3.0)
                    self.after(0, lambda: on_found(devs))
                except Exception as e:
                    self.after(0, lambda: on_fail("搜索失败：%s" % e))
            threading.Thread(target=work, daemon=True).start()

        def on_found(devs):
            set_busy(False, "发现 %d 台设备，可在 IP 下拉中选择。" % len(devs))
            if devs:
                ip_cb["values"] = [ip for ip, _x in devs]
                if not ip_var.get():
                    ip_var.set(devs[0][0])
            else:
                status_var.set("未发现设备：请确认电脑与摄像头同一网段，或手动填写 IP。")

        def do_get():
            ip = ip_var.get().strip()
            if not ip:
                messagebox.showwarning("提示", "请填写或选择设备 IP。", parent=dlg)
                return
            try:
                port = int(port_var.get().strip() or "80")
            except ValueError:
                messagebox.showwarning("提示", "端口必须是数字（常见 80/8000/8080）。", parent=dlg)
                return
            set_busy(True, "正在通过 ONVIF 获取 RTSP 地址…")
            u, p = user_var.get().strip(), pwd_var.get()
            def work():
                try:
                    rtsp, model = onvif_get_stream_uri(ip, port, u, p, 8)
                    self.after(0, lambda: on_ok(rtsp, model))
                except Exception as e:
                    self.after(0, lambda: on_fail(str(e)))
            threading.Thread(target=work, daemon=True).start()

        def on_ok(rtsp, model):
            set_busy(False, "获取成功%s。" % ("（%s）" % model if model else ""))
            result_var.set(rtsp)
            # 同步账号密码到主窗口
            if user_var.get():
                self.user_var.set(user_var.get())
            if pwd_var.get():
                self.pwd_var.set(pwd_var.get())

        def on_fail(msg):
            set_busy(False, "获取失败：%s" % msg)

        def fill_and_connect():
            rtsp = result_var.get().strip()
            if not rtsp:
                messagebox.showinfo("提示", "请先获取 RTSP 地址。", parent=dlg)
                return
            self.url_var.set(rtsp)
            if user_var.get():
                self.user_var.set(user_var.get())
            if pwd_var.get():
                self.pwd_var.set(pwd_var.get())
            dlg.destroy()
            self.connect()

        btn_search.configure(command=do_search)
        btn_get.configure(command=do_get)
        ttk.Button(bar, text="填入并连接", command=fill_and_connect).pack(side="right")
        ttk.Button(bar, text="仅填入", command=lambda: (
            self.url_var.set(result_var.get().strip()),
            dlg.destroy())).pack(side="right", padx=6)
        ttk.Button(bar, text="关闭", command=dlg.destroy).pack(side="right")

    def open_lan_scan(self):
        """一键扫描局域网摄像头：端口探测 + ONVIF 合并，列表点选后取流。"""
        if getattr(self, "_lan_dlg", None) is not None and self._lan_dlg.winfo_exists():
            self._lan_dlg.lift()
            self._lan_dlg.focus_force()
            return

        dlg = tk.Toplevel(self)
        self._lan_dlg = dlg
        dlg.title("局域网摄像头自动发现")
        dlg.geometry("880x600")
        dlg.minsize(780, 520)
        dlg.configure(bg="#dde5ee")
        dlg.transient(self)

        self._lan_rows_all = []
        self._lan_rows_view = []
        self._lan_scanning = False

        top = ttk.Frame(dlg, padding=(12, 10, 12, 0))
        top.pack(fill="x")
        ttk.Label(
            top,
            text="自动扫描本机所在局域网，识别摄像头（RTSP / 海康 / 大华 / 雄迈 / ONVIF）。"
                 "扫描为只读探测、不需要密码；真正取流时才需要摄像头账号密码。",
            foreground="#475569", wraplength=840, justify="left").pack(anchor="w")

        ctl = ttk.Frame(dlg, padding=(12, 8, 12, 0))
        ctl.pack(fill="x")
        btn_scan = ttk.Button(ctl, text="🔄 开始扫描")
        btn_scan.pack(side="left")
        show_all = tk.BooleanVar(value=False)
        ttk.Checkbutton(ctl, text="同时显示仅开放 Web 端口的设备（路由器/电脑等）",
                        variable=show_all).pack(side="left", padx=10)
        prog = ttk.Progressbar(ctl, mode="determinate", length=160)
        prog.pack(side="left", padx=8)
        status_var = tk.StringVar(value="尚未扫描。")
        ttk.Label(ctl, textvariable=status_var, foreground="#475569").pack(side="left", padx=6)

        lf = ttk.LabelFrame(dlg, text="发现的设备（双击：优先 ONVIF 取流，否则按品牌填入 RTSP）",
                            padding=6)
        lf.pack(fill="both", expand=True, padx=12, pady=8)
        cols = ("ip", "kind", "ports")
        tree = ttk.Treeview(lf, columns=cols, show="headings", selectmode="browse")
        tree.heading("ip", text="IP 地址")
        tree.heading("kind", text="类型 / 品牌")
        tree.heading("ports", text="开放端口")
        tree.column("ip", width=140, anchor="w")
        tree.column("kind", width=380, anchor="w")
        tree.column("ports", width=220, anchor="w")
        vsb = ttk.Scrollbar(lf, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        acc = ttk.Frame(dlg, padding=(12, 0, 12, 0))
        acc.pack(fill="x")
        ttk.Label(acc, text="用户名").pack(side="left")
        user_var = tk.StringVar(value=self.user_var.get())
        ttk.Entry(acc, textvariable=user_var, width=14).pack(side="left", padx=(4, 8))
        ttk.Label(acc, text="密码").pack(side="left")
        pwd_var = tk.StringVar(value=self.pwd_var.get())
        ttk.Entry(acc, textvariable=pwd_var, width=14, show="*").pack(side="left", padx=(4, 8))

        bar = ttk.Frame(dlg, padding=(12, 8, 12, 12))
        bar.pack(fill="x")
        btn_onvif = ttk.Button(bar, text="ONVIF 获取并连接")
        btn_onvif.pack(side="left")
        btn_rtsp = ttk.Button(bar, text="填入 RTSP 并连接")
        btn_rtsp.pack(side="left", padx=6)
        btn_fill = ttk.Button(bar, text="仅填入地址")
        btn_fill.pack(side="left")
        btn_copy = ttk.Button(bar, text="复制 IP")
        btn_copy.pack(side="left", padx=6)
        btn_save = ttk.Button(bar, text="💾 存为通道")
        btn_save.pack(side="left")
        ttk.Button(bar, text="关闭", command=dlg.destroy).pack(side="right")

        def selected_row():
            sel = tree.selection()
            if not sel:
                return None
            try:
                idx = int(sel[0])
            except ValueError:
                return None
            rows = self._lan_rows_view
            if 0 <= idx < len(rows):
                return rows[idx]
            return None

        def render():
            tree.delete(*tree.get_children())
            rows = self._lan_rows_all
            if not show_all.get():
                rows = [r for r in rows if r["high"]]
            self._lan_rows_view = rows
            for i, r in enumerate(rows):
                ports = ",".join(str(p) for p in sorted(r["ports"]))
                if not ports and r["onvif"]:
                    ports = "ONVIF"
                tree.insert("", "end", iid=str(i),
                            values=(r["ip"], r["kind"], ports))

        def set_busy(busy, msg):
            self._lan_scanning = busy
            state = "disabled" if busy else "normal"
            for b in (btn_scan, btn_onvif, btn_rtsp, btn_fill, btn_copy,
                      btn_save):
                b.configure(state=state)
            status_var.set(msg)

        def do_scan():
            if self._lan_scanning:
                return
            set_busy(True, "正在扫描局域网，请稍候…")
            prog.configure(mode="indeterminate")
            prog.start(12)
            tree.delete(*tree.get_children())

            def work():
                try:
                    nets, rows = scan_lan_cameras(
                        progress=lambda d, t: self.after(0, lambda: on_prog(d, t)))
                    self.after(0, lambda: on_done(nets, rows))
                except Exception as e:
                    self.after(0, lambda: on_fail(str(e)))

            threading.Thread(target=work, daemon=True).start()

        def on_prog(d, t):
            if not dlg.winfo_exists():
                return
            prog.stop()
            prog.configure(mode="determinate", maximum=max(t, 1), value=d)
            status_var.set("正在扫描 %d/%d 个地址…" % (d, t))

        def on_done(nets, rows):
            if not dlg.winfo_exists():
                return
            prog.stop()
            prog.configure(mode="determinate", value=100)
            self._lan_rows_all = rows
            render()
            if not nets:
                msg = "未检测到本机私网网段，请确认电脑已连 WiFi/网线。"
            else:
                high = sum(1 for r in rows if r["high"])
                msg = "网段 %s：发现 %d 台疑似摄像头/ONVIF 设备（共 %d 台开放端口设备）。" % (
                    "、".join(nets), high, len(rows))
            set_busy(False, msg)

        def on_fail(msg):
            if not dlg.winfo_exists():
                return
            prog.stop()
            prog.configure(mode="determinate", value=0)
            set_busy(False, "扫描失败：%s" % msg)

        def apply_cred():
            if user_var.get():
                self.user_var.set(user_var.get())
            if pwd_var.get():
                self.pwd_var.set(pwd_var.get())

        def fill_rtsp(connect):
            r = selected_row()
            if not r:
                messagebox.showinfo("提示", "请先在列表中选择一台设备。", parent=dlg)
                return
            apply_cred()
            self.url_var.set(r["rtsp"])
            if connect:
                dlg.destroy()
                self.connect()
            else:
                status_var.set("已填入 %s 的 RTSP 地址，可在主窗口调整后连接。" % r["ip"])

        def do_onvif(connect=True):
            r = selected_row()
            if not r:
                messagebox.showinfo("提示", "请先选择一台设备。", parent=dlg)
                return
            if not r["onvif"]:
                fill_rtsp(connect)
                return
            u, p = user_var.get().strip(), pwd_var.get()
            port = r.get("onvif_port") or 80
            set_busy(True, "正在通过 ONVIF 获取 %s 的 RTSP 地址…" % r["ip"])

            def work():
                try:
                    rtsp, model = onvif_get_stream_uri(r["ip"], port, u, p, 8)
                    self.after(0, lambda: on_onvif_ok(rtsp, model, u, p, connect))
                except Exception as e:
                    self.after(0, lambda: on_onvif_fail(str(e)))

            threading.Thread(target=work, daemon=True).start()

        def on_onvif_ok(rtsp, model, u, p, connect):
            if not dlg.winfo_exists():
                return
            self.url_var.set(rtsp)
            if u:
                self.user_var.set(u)
            if p:
                self.pwd_var.set(p)
            set_busy(False, "ONVIF 取流成功%s。" % ("（%s）" % model if model else ""))
            if connect:
                dlg.destroy()
                self.connect()

        def on_onvif_fail(msg):
            if not dlg.winfo_exists():
                return
            set_busy(False, "ONVIF 获取失败：%s（可改用“填入 RTSP”）" % msg)

        def copy_ip():
            r = selected_row()
            if not r:
                return
            dlg.clipboard_clear()
            dlg.clipboard_append(r["ip"])
            status_var.set("已复制 IP：%s" % r["ip"])

        def save_as_device():
            r = selected_row()
            if not r:
                messagebox.showinfo("提示", "请先在列表中选择一台设备。", parent=dlg)
                return
            apply_cred()
            ip = r.get("ip") or ""
            url = self.url_var.get().strip()
            if not url or (ip and ip not in url):
                url = r.get("rtsp") or ""
            if not url:
                messagebox.showwarning(
                    "提示", "该设备暂无 RTSP 地址，请先点“ONVIF 获取并连接”或“填入 RTSP”。",
                    parent=dlg)
                return
            default_name = r.get("model") or ip or "摄像头"
            name = simpledialog.askstring(
                "保存为摄像头通道",
                "给 %s 起个名字（如：门口、车间1、后院）：" % ip,
                initialvalue=default_name, parent=dlg)
            if name is None:
                return
            name = name.strip() or default_name
            self._upsert_device(
                name, url, self.user_var.get().strip(), self.pwd_var.get(),
                "", "", ip)
            status_var.set("已保存到“我的摄像头”：%s（下次可直接连接）" % name)

        def on_double(_event):
            r = selected_row()
            if not r:
                return
            if r["onvif"]:
                do_onvif(True)
            else:
                fill_rtsp(True)

        show_all.trace_add("write", lambda *_: render())
        tree.bind("<Double-1>", on_double)
        btn_scan.configure(command=do_scan)
        btn_onvif.configure(command=lambda: do_onvif(True))
        btn_rtsp.configure(command=lambda: fill_rtsp(True))
        btn_fill.configure(command=lambda: fill_rtsp(False))
        btn_copy.configure(command=copy_ip)
        btn_save.configure(command=save_as_device)
        dlg.protocol("WM_DELETE_WINDOW",
                     lambda: (setattr(self, "_lan_dlg", None), dlg.destroy()))
        dlg.after(300, do_scan)

    def choose_dir(self):
        d = filedialog.askdirectory(title="选择抓拍/录像保存目录",
                                     initialdir=self.dir_var.get() or SHOT_DIR_DEFAULT)
        if d:
            self.dir_var.set(d)
            self.save_dir = d
            self._persist()

    def open_dir(self):
        d = self.dir_var.get().strip()
        if not d:
            return
        try:
            os.makedirs(d, exist_ok=True)
            os.startfile(d)
        except Exception as e:
            self.log("无法打开目录：%s" % e, "err")

    def _persist(self):
        try:
            cfg = getattr(self.app, "cfg", None)
            if cfg is None:
                return
            cfg["netcam_history"] = self.history[:12]
            cfg["netcam_save_dir"] = self.dir_var.get().strip()
            cfg["netcam_transport"] = self.transport_var.get()
            cfg["netcam_devices"] = self.devices
            save_config(cfg)
        except Exception:
            pass

    # ---------------- 摄像头通道（类似录像机） ----------------
    @staticmethod
    def _ip_from_url(url):
        try:
            from urllib.parse import urlparse
            return urlparse(url).hostname or ""
        except Exception:
            return ""

    def _device_label(self, d):
        name = (d.get("name") or "").strip()
        ip = (d.get("ip") or "").strip() or self._ip_from_url(d.get("url", ""))
        if name and ip:
            return "%s（%s）" % (name, ip)
        return name or ip or d.get("url", "")

    def _refresh_dev_cb(self, select_idx=None):
        labels = [self._device_label(d) for d in self.devices]
        try:
            self.dev_cb["values"] = labels
        except Exception:
            return
        if select_idx is not None and 0 <= select_idx < len(labels):
            self.dev_cb.current(select_idx)
            self._cur_dev_idx = select_idx
        elif not labels:
            self.dev_var.set("")
            self._cur_dev_idx = -1

    def _on_device_pick(self):
        idx = self.dev_cb.current()
        if idx >= 0:
            self._load_device(idx)

    def _load_device(self, idx):
        if not (0 <= idx < len(self.devices)):
            return
        d = self.devices[idx]
        self.url_var.set(d.get("url", ""))
        self.user_var.set(d.get("user", ""))
        self.pwd_var.set(d.get("pwd", ""))
        if d.get("dir"):
            self.dir_var.set(d["dir"])
            self.save_dir = d["dir"]
        self._cur_dev_idx = idx
        self._cur_dev_name = d.get("name", "")
        self._loaded_url = d.get("url", "")
        self.log("已选择通道「%s」，录像/抓拍目录：%s" % (
            self._device_label(d), d.get("dir") or "全局默认"), "dim")

    def connect_selected_device(self):
        idx = self.dev_cb.current()
        if idx < 0:
            messagebox.showinfo(
                "提示",
                "请先在“我的摄像头”下拉中选择一个通道；\n"
                "或填好地址后点“保存当前”。", parent=self)
            return
        self._load_device(idx)
        self.connect()

    def _upsert_device(self, name, url, user="", pwd="", dir_="",
                       onvif="", ip="", select=True, update_idx=-1):
        url = (url or "").strip()
        if not url:
            return -1
        ip = (ip or "").strip() or self._ip_from_url(url)
        name = (name or "").strip() or ip or "摄像头"
        # 显式编辑某通道时更新它；否则按 URL/IP 匹配，匹配不到就新增，
        # 避免“下拉还停在旧通道、却填了新地址”时误覆盖。
        idx = update_idx if 0 <= update_idx < len(self.devices) else -1
        if idx < 0:
            for i, d in enumerate(self.devices):
                if d.get("url") == url or (ip and d.get("ip") == ip):
                    idx = i
                    break
        if idx >= 0:
            d = self.devices[idx]
            d["name"] = name
            d["url"] = url
            d["user"] = user
            d["pwd"] = pwd
            if dir_:
                d["dir"] = dir_
            if onvif:
                d["onvif"] = onvif
            if ip:
                d["ip"] = ip
        else:
            d = {"name": name, "url": url, "user": user, "pwd": pwd,
                 "dir": dir_, "onvif": onvif, "ip": ip}
            self.devices.append(d)
            idx = len(self.devices) - 1
        self._persist_devices()
        if select:
            self._refresh_dev_cb(idx)
            self._cur_dev_idx = idx
            self._cur_dev_name = name
        return idx

    def save_current_device(self):
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning("提示", "请先填写或选择摄像头地址。", parent=self)
            return
        ip = self._ip_from_url(url)
        cur = self.dev_cb.current()
        default_name = ""
        if 0 <= cur < len(self.devices):
            default_name = self.devices[cur].get("name", "")
        if not default_name:
            default_name = ip or "摄像头"
        name = simpledialog.askstring(
            "保存摄像头通道",
            "给这路摄像头起个名字（如：门口、车间1、后院）：",
            initialvalue=default_name, parent=self)
        if name is None:
            return
        name = name.strip() or ip or "摄像头"
        d = self.dir_var.get().strip() or self.save_dir
        # 仅当表单地址仍是所选通道原地址时，才视为“编辑该通道”；
        # 若地址已改成另一路，则按新地址匹配或新增，不覆盖旧通道。
        update_idx = -1
        cur = self.dev_cb.current()
        if (0 <= cur < len(self.devices) and self._loaded_url and
                self._loaded_url == self.devices[cur].get("url")):
            update_idx = cur
        self._upsert_device(
            name, url, self.user_var.get().strip(), self.pwd_var.get(),
            d, "", ip, update_idx=update_idx)
        self.log("已保存通道「%s」（%s），录像目录：%s" % (name, ip, d), "ok")

    def delete_selected_device(self):
        idx = self.dev_cb.current()
        if idx < 0:
            messagebox.showinfo("提示", "请先选择要删除的通道。", parent=self)
            return
        d = self.devices[idx]
        if not messagebox.askyesno(
                "确认删除",
                "确定删除通道「%s」吗？\n（仅删除本机保存的连接信息，不会删除录像文件）"
                % self._device_label(d), parent=self):
            return
        del self.devices[idx]
        self._persist_devices()
        self._refresh_dev_cb()
        self._cur_dev_idx = -1
        self._cur_dev_name = ""
        self.log("已删除通道：%s" % self._device_label(d), "dim")

    def _rename_device(self, idx, parent=None):
        if not (0 <= idx < len(self.devices)):
            return
        d = self.devices[idx]
        old = (d.get("name") or "").strip() or self._ip_from_url(d.get("url", ""))
        name = simpledialog.askstring(
            "重命名摄像头", "新名称（如：门口、车间1、后院）：",
            initialvalue=old, parent=parent or self)
        if name is None:
            return
        name = name.strip()
        if not name:
            messagebox.showwarning("提示", "名称不能为空。", parent=parent or self)
            return
        d["name"] = name
        self._persist_devices()
        if self._cur_dev_idx == idx:
            self._cur_dev_name = name
        self._refresh_dev_cb(idx)
        self.log("通道已重命名为「%s」。" % name, "ok")

    def _change_device_dir(self, idx, parent=None):
        if not (0 <= idx < len(self.devices)):
            return
        d = self.devices[idx]
        cur = d.get("dir", "") or self.save_dir or SHOT_DIR_DEFAULT
        title = "选择「%s」的录像/抓拍保存目录" % (
            d.get("name") or d.get("ip") or "摄像头")
        p = filedialog.askdirectory(title=title, initialdir=cur,
                                     parent=parent or self)
        if not p:
            return
        d["dir"] = p
        self._persist_devices()
        if self._cur_dev_idx == idx:
            self.dir_var.set(p)
            self.save_dir = p
        self._refresh_dev_cb(idx)
        self.log("通道「%s」的录像目录已改为：%s" % (
            d.get("name") or d.get("ip") or "摄像头", p), "ok")

    def _edit_device_full(self, idx, parent=None, after=None):
        if not (0 <= idx < len(self.devices)):
            return
        data = self._edit_device_dialog(self.devices[idx])
        if not data:
            return
        self._upsert_device(
            data["name"], data["url"], data["user"], data["pwd"],
            data["dir"], data["onvif"], data["ip"],
            select=False, update_idx=idx)
        self._refresh_dev_cb(idx)
        if after:
            after()

    def _delete_device_idx(self, idx, parent=None, after=None):
        if not (0 <= idx < len(self.devices)):
            return
        d = self.devices[idx]
        if not messagebox.askyesno(
                "确认删除",
                "确定删除通道「%s」吗？\n（仅删除本机保存的连接信息，不会删除录像文件）"
                % self._device_label(d), parent=parent or self):
            return
        del self.devices[idx]
        self._persist_devices()
        if self._cur_dev_idx == idx:
            self._cur_dev_idx = -1
            self._cur_dev_name = ""
        elif self._cur_dev_idx > idx:
            self._cur_dev_idx -= 1
        self._refresh_dev_cb()
        if after:
            after()

    def _connect_device_idx(self, idx):
        if not (0 <= idx < len(self.devices)):
            return
        self._load_device(idx)
        self.connect()

    def _device_context_menu(self, idx, parent, after=None, on_connect=None):
        """通道右键菜单：重命名 / 改录像目录 / 编辑 / 连接 / 删除。
        after：增删改后刷新外部列表（如管理窗口表格）；on_connect：
        自定义连接动作（管理窗口需先关闭自身）。"""
        if not (0 <= idx < len(self.devices)):
            return None

        def wrap(fn):
            def w():
                fn()
                if after:
                    after()
            return w

        menu = tk.Menu(parent, tearoff=0)
        menu.add_command(
            label="✏️ 重命名",
            command=wrap(lambda: self._rename_device(idx, parent)))
        menu.add_command(
            label="📁 修改录像保存目录",
            command=wrap(lambda: self._change_device_dir(idx, parent)))
        menu.add_separator()
        menu.add_command(
            label="编辑全部信息…",
            command=wrap(lambda: self._edit_device_full(idx, parent)))
        menu.add_command(
            label="连接此通道",
            command=lambda: (on_connect() if on_connect
                            else self._connect_device_idx(idx)))
        menu.add_separator()
        menu.add_command(
            label="删除此通道",
            command=wrap(lambda: self._delete_device_idx(idx, parent)))
        return menu

    def _on_dev_cb_right(self, event):
        idx = self.dev_cb.current()
        if idx < 0:
            messagebox.showinfo(
                "提示", "请先在“我的摄像头”下拉中选择要操作的通道，再点右键。",
                parent=self)
            return
        menu = self._device_context_menu(idx, self)
        if menu is None:
            return
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _persist_devices(self):
        try:
            cfg = getattr(self.app, "cfg", None)
            if cfg is None:
                return
            cfg["netcam_devices"] = self.devices
            save_config(cfg)
        except Exception:
            pass

    def open_device_manager(self):
        if getattr(self, "_dev_mgr_dlg", None) is not None and \
                self._dev_mgr_dlg.winfo_exists():
            self._dev_mgr_dlg.lift()
            return
        dlg = tk.Toplevel(self)
        self._dev_mgr_dlg = dlg
        dlg.title("摄像头通道管理（类似录像机通道）")
        dlg.geometry("840x470")
        dlg.minsize(740, 390)
        dlg.configure(bg="#dde5ee")
        dlg.transient(self)

        ttk.Label(dlg,
                  text="共 %d 路摄像头；双击可直接连接，右键可重命名或修改录像目录。"
                       % len(self.devices),
                  foreground="#475569").pack(anchor="w", padx=14, pady=(12, 6))

        cols = ("name", "ip", "dir", "url")
        tree = ttk.Treeview(dlg, columns=cols, show="headings", selectmode="browse")
        tree.heading("name", text="名称")
        tree.heading("ip", text="IP")
        tree.heading("dir", text="录像/抓拍目录")
        tree.heading("url", text="视频流地址")
        tree.column("name", width=130, anchor="w")
        tree.column("ip", width=120, anchor="w")
        tree.column("dir", width=220, anchor="w")
        tree.column("url", width=300, anchor="w")
        vsb = ttk.Scrollbar(dlg, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side="left", fill="both", expand=True, padx=(14, 0), pady=(0, 8))
        vsb.pack(side="left", fill="y", pady=(0, 8), padx=(0, 4))

        def render():
            tree.delete(*tree.get_children())
            for i, d in enumerate(self.devices):
                tree.insert("", "end", iid=str(i), values=(
                    d.get("name", ""), d.get("ip", ""),
                    d.get("dir", "") or "（全局默认）", d.get("url", "")))

        def selected_idx():
            sel = tree.selection()
            if not sel:
                return -1
            try:
                return int(sel[0])
            except Exception:
                return -1

        def add():
            data = self._edit_device_dialog(None)
            if data:
                self._upsert_device(data["name"], data["url"], data["user"],
                                    data["pwd"], data["dir"], data["onvif"],
                                    data["ip"])
                render()

        def edit():
            i = selected_idx()
            if i < 0:
                messagebox.showinfo("提示", "请先选择一路摄像头。", parent=dlg)
                return
            data = self._edit_device_dialog(self.devices[i])
            if data:
                self._upsert_device(data["name"], data["url"], data["user"],
                                    data["pwd"], data["dir"], data["onvif"],
                                    data["ip"], select=False, update_idx=i)
                render()
                self._refresh_dev_cb(i)

        def remove():
            i = selected_idx()
            if i < 0:
                return
            d = self.devices[i]
            if messagebox.askyesno("确认删除",
                                   "删除通道「%s」？" % self._device_label(d),
                                   parent=dlg):
                del self.devices[i]
                self._persist_devices()
                self._refresh_dev_cb()
                render()

        def connect():
            i = selected_idx()
            if i < 0:
                messagebox.showinfo("提示", "请先选择一路摄像头。", parent=dlg)
                return
            self._load_device(i)
            dlg.destroy()
            self.connect()

        tree.bind("<Double-1>", lambda _e: connect())

        def on_tree_right(event):
            row = tree.identify_row(event.y)
            if not row:
                return
            tree.selection_set(row)
            tree.focus(row)
            try:
                i = int(row)
            except Exception:
                return
            menu = self._device_context_menu(
                i, dlg, after=render, on_connect=connect)
            if menu is not None:
                menu.tk_popup(event.x_root, event.y_root)

        tree.bind("<Button-3>", on_tree_right)

        bar = ttk.Frame(dlg)
        bar.pack(fill="x", padx=14, pady=(0, 12))
        ttk.Button(bar, text="新增", command=add).pack(side="left")
        ttk.Button(bar, text="编辑", command=edit).pack(side="left", padx=6)
        ttk.Button(bar, text="删除", command=remove).pack(side="left")
        ttk.Button(bar, text="连接选中", command=connect).pack(side="left", padx=6)
        ttk.Button(bar, text="关闭", command=dlg.destroy).pack(side="right")

        def on_close():
            self._dev_mgr_dlg = None
            dlg.destroy()

        dlg.protocol("WM_DELETE_WINDOW", on_close)
        render()

    def _edit_device_dialog(self, existing):
        """模态编辑单路通道，返回 dict 或 None。"""
        d = existing or {}
        dlg = tk.Toplevel(self)
        dlg.title("编辑摄像头通道" if existing else "新增摄像头通道")
        dlg.geometry("580x440")
        dlg.minsize(540, 410)
        dlg.configure(bg="#dde5ee")
        dlg.transient(self)
        dlg.grab_set()

        vars_ = {}
        rows = [
            ("名称（如：门口）", "name", 34),
            ("视频流地址 rtsp://…", "url", 48),
            ("用户名", "user", 20),
            ("密码", "pwd", 20),
            ("ONVIF 地址（可选）", "onvif", 48),
            ("IP（可选，留空自动解析）", "ip", 24),
        ]
        for r, (label, key, w) in enumerate(rows):
            ttk.Label(dlg, text=label).grid(row=r, column=0, sticky="e",
                                            padx=(14, 6), pady=5)
            var = tk.StringVar(value=d.get(key, ""))
            ttk.Entry(dlg, textvariable=var, width=w,
                      show="*" if key == "pwd" else "").grid(
                row=r, column=1, sticky="we", padx=(0, 14), pady=5)
            vars_[key] = var

        ttk.Label(dlg, text="录像/抓拍目录（留空用全局目录）").grid(
            row=len(rows), column=0, sticky="e", padx=(14, 6), pady=5)
        dir_var = tk.StringVar(value=d.get("dir", ""))
        ttk.Entry(dlg, textvariable=dir_var, width=38).grid(
            row=len(rows), column=1, sticky="we", padx=(0, 6), pady=5)

        def browse():
            init = dir_var.get() or self.save_dir or SHOT_DIR_DEFAULT
            p = filedialog.askdirectory(title="选择该通道的录像保存目录",
                                         initialdir=init, parent=dlg)
            if p:
                dir_var.set(p)

        ttk.Button(dlg, text="浏览…", command=browse).grid(
            row=len(rows), column=2, padx=(0, 14), pady=5)
        dlg.columnconfigure(1, weight=1)

        result = {"ok": False}

        def ok():
            url = vars_["url"].get().strip()
            if not url:
                messagebox.showwarning("提示", "请填写视频流地址。", parent=dlg)
                return
            result.update({
                "name": vars_["name"].get().strip(),
                "url": url,
                "user": vars_["user"].get().strip(),
                "pwd": vars_["pwd"].get(),
                "onvif": vars_["onvif"].get().strip(),
                "ip": vars_["ip"].get().strip(),
                "dir": dir_var.get().strip(),
            })
            result["ok"] = True
            dlg.destroy()

        bf = ttk.Frame(dlg)
        bf.grid(row=len(rows) + 1, column=0, columnspan=3, pady=14)
        ttk.Button(bf, text="保存", command=ok).pack(side="left", padx=8)
        ttk.Button(bf, text="取消", command=dlg.destroy).pack(side="left")
        dlg.bind("<Return>", lambda _e: ok())
        dlg.wait_window()
        return result if result["ok"] else None

    def _file_prefix(self):
        import re
        name = (self._cur_dev_name or "").strip()
        if not name:
            return "网络摄像头"
        safe = re.sub(r'[\\/:*?"<>|\s]+', "_", name).strip("_")
        return (safe[:30] or "网络摄像头")

    def log(self, msg, level="info"):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        color = {"ok": "#15803d", "err": "#b91c1c", "warn": "#b45309",
                 "dim": "#64748b"}.get(level, "#334155")
        try:
            self.logbox.configure(state="normal")
            self.logbox.insert("end", "[%s] %s\n" % (ts, msg))
            self.logbox.tag_add(level, "end-2l", "end-1l")
            self.logbox.tag_config(level, foreground=color)
            self.logbox.see("end")
            self.logbox.configure(state="disabled")
        except tk.TclError:
            pass

    # ---------------- 地址处理 ----------------
    def _build_url(self):
        url = self.url_var.get().strip()
        if not url:
            return ""
        user = self.user_var.get().strip()
        pwd = self.pwd_var.get().strip()
        # 兼容旧模板里的中文占位符（用户名/密码），按上方输入框的值替换
        if "用户名" in url or "密码" in url:
            from urllib.parse import quote as _q
            if user:
                url = url.replace("用户名", _q(user, safe=""))
            if pwd:
                url = url.replace("密码", _q(pwd, safe=""))
            # 账号或密码缺失时，移除残留的 userinfo 段，避免把中文占位符当主机名
            if "用户名" in url or "密码" in url:
                import re as _re
                url = _re.sub(r"://[^/@]*@", "://", url, count=1)
        # 若填了账号密码且 URL 未自带凭据，则注入
        if user and "://" in url and "@" not in url.split("://", 1)[1].split("/", 1)[0]:
            from urllib.parse import quote
            u = quote(user, safe="")
            p = quote(pwd, safe="")
            scheme, rest = url.split("://", 1)
            url = "%s://%s:%s@%s" % (scheme, u, p, rest)
        return url

    def _apply_transport_env(self, url):
        """在首次 import cv2 前设置 RTSP 传输方式（OpenCV/FFmpeg 读取该环境变量）。"""
        t = self.transport_var.get()
        if t.startswith("RTSP / TCP") or (t == self.TRANSPORTS[0] and url.lower().startswith("rtsp://")):
            os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"
        elif t.startswith("RTSP / UDP"):
            os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;udp"
        else:
            os.environ.pop("OPENCV_FFMPEG_CAPTURE_OPTIONS", None)

    def _import_cv2(self):
        try:
            import cv2  # noqa
            from PIL import Image, ImageTk  # noqa
            return cv2, Image, ImageTk
        except Exception as e:
            self.log("缺少视频解码组件（opencv/PIL）：%s" % e, "err")
            return None

    # ---------------- 连接 / 断开 ----------------
    def connect(self):
        if self.running:
            return
        url = self._build_url()
        if not url:
            messagebox.showwarning("提示", "请先填写摄像头流地址（RTSP 或 HTTP）。", parent=self)
            return
        if "://" not in url:
            messagebox.showwarning("提示", "地址格式不正确，应以 rtsp:// 或 http(s):// 开头。", parent=self)
            return
        self._last_url = url
        cv2_mod = self._import_cv2()
        if cv2_mod is None:
            return
        self._apply_transport_env(url)

        # 历史（保存原始地址，含凭据；本地 config）
        raw = self.url_var.get().strip()
        if raw and raw not in self.history:
            self.history.insert(0, raw)
            self.history = self.history[:12]
            self.url_cb["values"] = self.history
        # 若该地址属于已保存通道，记录通道名用于抓拍/录像文件命名
        self._cur_dev_name = ""
        ip = self._ip_from_url(raw)
        for d in self.devices:
            if d.get("url") == raw or (ip and d.get("ip") == ip):
                self._cur_dev_name = d.get("name", "")
                break
        self._persist()

        self.running = True
        self.btn_conn.configure(state="disabled")
        self.btn_disc.configure(state="normal")
        self.btn_shot.configure(state="disabled")
        self.btn_rec.configure(state="disabled")
        self.status_var.set("状态：正在连接…")
        self.log("正在连接：%s" % self._mask_url(url), "dim")
        self.reader = threading.Thread(target=self._reader_loop,
                                       args=(url,), daemon=True)
        self.reader.start()

    def disconnect(self):
        if not self.running and self.cap is None:
            return
        self.running = False
        self._stop_writer(finalize=True)
        cap = self.cap
        self.cap = None
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass
        self.btn_conn.configure(state="normal")
        self.btn_disc.configure(state="disabled")
        self.btn_shot.configure(state="disabled")
        self.btn_rec.configure(state="disabled")
        for b in (self.btn_rot, self.btn_zin, self.btn_zout, self.btn_fit,
                  self.btn_ptz, self.btn_night, self.btn_flicker,
                  self.btn_audio, self.btn_talk, self.btn_feat):
            b.configure(state="disabled")
        self.status_var.set("状态：已断开")
        self.video.configure(image="", text="已断开\n\n可修改地址后重新连接。")
        self.tk_img = None
        self.log("已断开连接。", "dim")

    def _mask_url(self, url):
        try:
            if "://" in url and "@" in url.split("://", 1)[1]:
                scheme, rest = url.split("://", 1)
                cred, host = rest.split("@", 1)
                user = cred.split(":", 1)[0]
                return "%s://%s:***@%s" % (scheme, user, host)
        except Exception:
            pass
        return url

    def _reader_loop(self, url):
        cv2, _Image, _ImageTk = self._import_cv2()
        cap = None
        try:
            cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass
            if not cap.isOpened():
                self.after(0, lambda: self._on_connect_failed(
                    "无法打开视频流：请检查地址、账号密码、网络与摄像头是否在线。"))
                return
            self.cap = cap
            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
            self.after(0, lambda: self._on_connected(w, h, fps))

            fail = 0
            while self.running:
                ok, frame = cap.read()
                if not ok or frame is None:
                    fail += 1
                    if fail >= 30:
                        self.after(0, lambda: self._on_connect_failed("读取视频流中断（连续取帧失败）。"))
                        break
                    time.sleep(0.05)
                    continue
                fail = 0
                with self._lock:
                    self.latest = frame
                self._fps_n += 1
                # 录像写入（在读取线程，避免跨线程操作 writer）
                if self.recording and self.writer is not None:
                    try:
                        out = self._rotate_frame(frame)
                        if self._rec_w and (
                                out.shape[1] != self._rec_w or out.shape[0] != self._rec_h):
                            out = cv2.resize(out, (self._rec_w, self._rec_h))
                        self.writer.write(out)
                    except Exception:
                        pass
            # 结束录像封装
            if self._finalize_rec:
                self._release_writer()
        except Exception as e:
            self.after(0, lambda: self._on_connect_failed("拉流异常：%s" % e))
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass
            self.cap = None
            self.after(0, self._on_reader_exit)

    def _on_connected(self, w, h, fps):
        self.frame_w, self.frame_h = w, h
        self.stream_fps = fps if fps and fps > 0 else 0.0
        self.shown_frames = 0
        self._fps_t0 = time.time()
        self._fps_n = 0
        self.btn_shot.configure(state="normal")
        self.btn_rec.configure(state="normal")
        for b in (self.btn_rot, self.btn_zin, self.btn_zout, self.btn_fit,
                  self.btn_ptz, self.btn_night, self.btn_flicker,
                  self.btn_audio, self.btn_talk, self.btn_feat):
            b.configure(state="normal")
        self.status_var.set("状态：已连接 %dx%d" % (w, h))
        self.log("连接成功：%dx%d%s。" % (
            w, h, ("，标称 %.1f fps" % fps) if fps and fps > 0 else ""), "ok")
        # 后台探测 ONVIF 控制能力（云台/成像/回放）
        threading.Thread(target=self._probe_onvif_async, daemon=True).start()

    def _diagnose_url(self):
        """连接失败时，针对最常见的“把网页地址当成视频流”给出可操作提示。"""
        url = getattr(self, "_last_url", "") or self.url_var.get().strip()
        if not url:
            return ""
        low = url.lower()
        if low.startswith("rtsp://"):
            return ("提示：RTSP 地址不能用浏览器直接打开，需在本软件内播放（也可用 VLC 验证）。"
                    "若仍失败，多为账号密码错误、554 端口不通、传输协议(TCP/UDP)不匹配或摄像头离线。")
        if low.startswith("http://") or low.startswith("https://"):
            streamish = any(k in low for k in (
                ".mjpg", ".mjpeg", "/video", "stream", ".m3u8", ".flv",
                "/live", "cgi", "snapshot", "jpg", "jpeg"))
            if not streamish:
                return ("提示：该地址看起来是摄像头的网页管理界面（浏览器能打开），"
                        "但它不是视频流地址，所以无法在此显示画面。请点"
                        "“ONVIF 自动发现 / 获取 RTSP 地址”，或在“常见模板”中选择 "
                        "MJPEG/HLS 流地址。")
        return ""

    def _on_connect_failed(self, msg):
        self.running = False
        self.cap = None
        self.btn_conn.configure(state="normal")
        self.btn_disc.configure(state="disabled")
        self.btn_shot.configure(state="disabled")
        self.btn_rec.configure(state="disabled")
        for b in (self.btn_rot, self.btn_zin, self.btn_zout, self.btn_fit,
                  self.btn_ptz, self.btn_night, self.btn_flicker,
                  self.btn_audio, self.btn_talk, self.btn_feat):
            b.configure(state="disabled")
        self.status_var.set("状态：连接失败")
        self.video.configure(image="", text="连接失败\n\n请查看下方日志中的原因与解决提示。")
        self.tk_img = None
        hint = self._diagnose_url()
        if hint:
            msg = msg + "\n" + hint
        self.log(msg, "err")

    def _on_reader_exit(self):
        if not self.running:
            self.btn_conn.configure(state="normal")
            self.btn_disc.configure(state="disabled")
            self.btn_shot.configure(state="disabled")
            self.btn_rec.configure(state="disabled")
            for b in (self.btn_rot, self.btn_zin, self.btn_zout, self.btn_fit,
                      self.btn_ptz, self.btn_night, self.btn_flicker, self.btn_feat):
                b.configure(state="disabled")

    # ---------------- 画面刷新（UI 线程定时取最新帧） ----------------
    def _tick(self):
        if not self.winfo_exists():
            return
        try:
            cv2, Image, ImageTk = self._import_cv2()
            if cv2 is not None:
                with self._lock:
                    frame = None if self.latest is None else self.latest.copy()
                if frame is not None:
                    frame = self._rotate_frame(frame)
                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    img = Image.fromarray(rgb)
                    cw = max(100, self.video_wrap.winfo_width() - 16)
                    ch = max(100, self.video_wrap.winfo_height() - 26 - 52)
                    iw, ih = img.size
                    scale = min(cw / iw, ch / ih) * self.zoom
                    if scale > 0:
                        nw, nh = max(1, int(iw * scale)), max(1, int(ih * scale))
                        img = img.resize((nw, nh), Image.BILINEAR)
                    self.tk_img = ImageTk.PhotoImage(img)
                    self.video.configure(image=self.tk_img, text="")
        except Exception:
            pass
        self.tick_job = self.after(33, self._tick)

    # ---------------- 画面旋转 / 缩放 ----------------
    def _rotate_frame(self, frame):
        import cv2
        deg = self.rotate_deg % 360
        if deg == 90:
            return cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
        if deg == 180:
            return cv2.rotate(frame, cv2.ROTATE_180)
        if deg == 270:
            return cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
        return frame

    def rotate_frame(self):
        self.rotate_deg = (self.rotate_deg + 90) % 360
        self.btn_rot.configure(text="🔄 旋转 %d°" % self.rotate_deg)
        self.log("画面旋转为 %d°（预览与抓拍生效；录像按开始录像时的方向）。"
                 % self.rotate_deg, "dim")

    def zoom_in(self):
        self.zoom = min(4.0, round(self.zoom + 0.25, 2))

    def zoom_out(self):
        self.zoom = max(0.5, round(self.zoom - 0.25, 2))

    def zoom_fit(self):
        self.zoom = 1.0

    def _stat_tick(self):
        if not self.winfo_exists():
            return
        try:
            now = time.time()
            dt = now - self._fps_t0
            if dt >= 1.0:
                self.shown_frames = int(self._fps_n / dt)
                self._fps_t0 = now
                self._fps_n = 0
            if self.running:
                rec = ""
                if self.recording:
                    sec = int(now - self._rec_start)
                    rec = "  ●录像 %02d:%02d" % (sec // 60, sec % 60)
                self.status_var.set(
                    "状态：%dx%d  实际约 %d fps%s" % (
                        self.frame_w, self.frame_h, self.shown_frames, rec))
        except Exception:
            pass
        self._stat_job = self.after(1000, self._stat_tick)

    # ---------------- 抓拍 ----------------
    def snapshot(self):
        with self._lock:
            frame = None if self.latest is None else self.latest.copy()
        if frame is None:
            messagebox.showinfo("提示", "当前没有可保存的画面，请先连接视频流。", parent=self)
            return
        frame = self._rotate_frame(frame)
        d = self.dir_var.get().strip() or self.save_dir
        try:
            os.makedirs(d, exist_ok=True)
        except Exception as e:
            messagebox.showerror("错误", "无法创建保存目录：%s" % e, parent=self)
            return
        fn = "%s_%s.jpg" % (
            self._file_prefix(),
            datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        path = os.path.join(d, fn)
        cv2, _I, _T = self._import_cv2()
        try:
            # imencode + tofile 兼容中文路径（cv2.imwrite 不支持非 ASCII 路径）
            ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
            if not ok:
                raise RuntimeError("JPEG 编码失败")
            buf.tofile(path)
        except Exception as e:
            self.log("抓拍失败：%s" % e, "err")
            return
        self.log("已保存抓拍：%s" % path, "ok")

    # ---------------- 录像 ----------------
    def toggle_record(self):
        if self.recording:
            self._stop_writer(finalize=True)
            self.btn_rec.configure(text="● 开始录像", bg="#16a34a")
            self.log("正在封装录像文件…", "dim")
            return
        with self._lock:
            frame = None if self.latest is None else self.latest.copy()
        if frame is None:
            messagebox.showinfo("提示", "当前没有可录制的画面，请先连接视频流。", parent=self)
            return
        frame = self._rotate_frame(frame)
        cv2, _I, _T = self._import_cv2()
        h, w = frame.shape[:2]
        self._rec_w, self._rec_h = w, h
        fps = self.stream_fps if self.stream_fps and self.stream_fps > 0 else 20.0
        # 先写纯英文临时路径，结束后再移动到中文目标目录
        tmp = os.path.join(tempfile.gettempdir(),
                           "netcam_%d.mp4" % int(time.time() * 1000))
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(tmp, fourcc, fps, (w, h))
        if not writer.isOpened():
            writer.release()
            messagebox.showerror("错误", "无法初始化录像编码器（mp4v）。", parent=self)
            return
        self.writer = writer
        self._rec_tmp = tmp
        self._rec_start = time.time()
        self._finalize_rec = False
        self.recording = True
        self.btn_rec.configure(text="■ 停止录像", bg="#dc2626")
        self.log("开始录像（%dx%d @ %.0ffps），停止后保存到：%s" % (
            w, h, fps, self.dir_var.get().strip() or self.save_dir), "ok")

    def _stop_writer(self, finalize=True):
        self.recording = False
        self._finalize_rec = finalize
        # 真正 release/move 由读取线程在写循环结束后执行，避免跨线程竞争；
        # 若读取线程已退出，则这里直接收尾。
        if self.reader is None or not self.reader.is_alive():
            self._release_writer()

    def _release_writer(self):
        writer = self.writer
        tmp = self._rec_tmp
        self.writer = None
        self._rec_tmp = ""
        if writer is not None:
            try:
                writer.release()
            except Exception:
                pass
        if tmp and os.path.isfile(tmp):
            d = self.dir_var.get().strip() or self.save_dir
            try:
                os.makedirs(d, exist_ok=True)
                fn = "%s_%s.mp4" % (
                    self._file_prefix(),
                    datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
                dst = os.path.join(d, fn)
                shutil.move(tmp, dst)
                self.after(0, lambda: self.log("录像已保存：%s" % dst, "ok"))
            except Exception as e:
                self.after(0, lambda: self.log("录像移动失败（临时文件仍在）：%s；%s" % (tmp, e), "err"))
        self._finalize_rec = False

    # ---------------- ONVIF 能力探测 / 云台 / 成像 ----------------
    def _current_host(self):
        u = self.url_var.get().strip()
        if not u or "://" not in u:
            return ""
        try:
            rest = u.split("://", 1)[1].split("/", 1)[0]
            if "@" in rest:
                rest = rest.split("@", 1)[1]
            return rest.split(":")[0]
        except Exception:
            return ""

    def _detect_onvif(self):
        host = self._current_host()
        u = self.user_var.get().strip()
        p = self.pwd_var.get()
        url = self._onvif_device_url
        if not url and host:
            try:
                for ip, x in onvif_discover(2.5):
                    if ip == host:
                        url = x
                        break
            except Exception:
                pass
        if not url and host:
            for port in (80, 8000, 8080, 6688, 8899):
                for path in ("/onvif/device_service", "/onvif/Device"):
                    cand = "http://%s:%d%s" % (host, port, path)
                    try:
                        _onvif_soap_post(
                            cand,
                            _onvif_envelope(
                                '<tds:GetCapabilities><tds:Category>All</tds:Category>'
                                '</tds:GetCapabilities>', u, p), 2)
                        url = cand
                        break
                    except Exception:
                        continue
                if url:
                    break
        if not url:
            raise RuntimeError("未找到 ONVIF 设备服务（可先用“ONVIF 手动获取”搜索，"
                               "或确认摄像头已开启 ONVIF）。")
        info = onvif_probe(url, u, p, 6)
        self._onvif_device_url = url
        return info

    def _probe_onvif_async(self, then=None):
        if self._onvif_probing:
            if then:
                self.after(400, lambda: self._ensure_onvif(then))
            return
        self._onvif_probing = True

        def work():
            info, err = None, ""
            try:
                info = self._detect_onvif()
            except Exception as e:
                err = str(e)
            self.after(0, lambda: self._on_probe_done(info, err, then))

        threading.Thread(target=work, daemon=True).start()

    def _ensure_onvif(self, then):
        if self.onvif_info and self.onvif_info.get("device_url"):
            then(self.onvif_info)
        else:
            self._probe_onvif_async(then)

    def _on_probe_done(self, info, err, then):
        self._onvif_probing = False
        if info:
            self.onvif_info = info
            caps = []
            if info.get("ptz_xaddr"):
                caps.append("云台")
            if info.get("imaging_xaddr"):
                caps.append("夜视/成像")
            if info.get("events_xaddr"):
                caps.append("事件")
            if info.get("recording_xaddr") or info.get("replay_xaddr"):
                caps.append("录像回放")
            model = ("（%s %s）" % (info["manufacturer"], info["model"])).strip()
            self.log("ONVIF 已连接%s，可用能力：%s。" % (
                model, "、".join(caps) if caps else "仅基础取流"), "ok")
        else:
            self.log("ONVIF 控制探测失败：%s" % (err or "未知错误"), "warn")
        if then:
            try:
                then(info)
            except Exception:
                pass

    # ---------------- 悬浮面板切换 ----------------
    def _hide_overlays(self):
        for name in ("ptz_panel", "night_panel", "flicker_panel", "feat_panel"):
            w = getattr(self, name, None)
            if w is not None:
                try:
                    w.place_forget()
                except Exception:
                    pass

    def _show_overlay(self, panel, anchor="se", x=-8, y=-52):
        self._hide_overlays()
        panel.place(relx=1.0 if anchor.endswith("e") else 0.0,
                    rely=1.0, anchor=anchor, x=x, y=y)
        panel.lift()

    # ---------------- 云台（画面内悬浮方向盘） ----------------
    def toggle_ptz_panel(self):
        if self.ptz_panel.winfo_ismapped():
            self.ptz_panel.place_forget()
            self._ptz_stop()
            return

        def show(info):
            if not info or not info.get("ptz_xaddr") or not info.get("profile_token"):
                messagebox.showinfo(
                    "云台控制",
                    "未获取到云台(PTZ)能力。\n\n可能原因：\n"
                    "1. 该摄像头是枪机/定焦，本身不支持转动；\n"
                    "2. 摄像头未开启 ONVIF 或账号无 PTZ 权限；\n"
                    "3. 需要在上方填写摄像头账号密码后重新连接。",
                    parent=self)
                return
            self._show_overlay(self.ptz_panel, "se", -8, -52)

        self._ensure_onvif(show)

    def _ptz_send(self, pan, tilt, zoom):
        info = self.onvif_info
        if not info or not info.get("ptz_xaddr") or not info.get("profile_token"):
            return
        speed = getattr(self, "_ptz_speed_var", None)
        s = speed.get() if speed else 0.5
        pan, tilt, zoom = pan * s, tilt * s, zoom * s
        u = self.user_var.get().strip()
        p = self.pwd_var.get()

        def work():
            try:
                onvif_ptz_move(info["ptz_xaddr"], info["profile_token"],
                               pan, tilt, zoom, u, p, 4)
            except Exception as e:
                self.after(0, lambda: self.log("云台指令失败：%s" % e, "err"))

        threading.Thread(target=work, daemon=True).start()

    def _ptz_stop(self):
        info = self.onvif_info
        if not info or not info.get("ptz_xaddr") or not info.get("profile_token"):
            return
        u = self.user_var.get().strip()
        p = self.pwd_var.get()

        def work():
            try:
                onvif_ptz_stop(info["ptz_xaddr"], info["profile_token"], u, p, 4)
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()

    # ---------------- 夜视 / 抗闪烁 ----------------
    def _on_proto_change(self, _evt=None):
        name = self.proto_var.get()
        self.log("控制协议切换为：%s。" % name, "dim")
        if self.onvif_info and hasattr(self, "img_status_var"):
            self._imaging_refresh(self.img_status_var)

    def _active_proto(self):
        sel = self.proto_var.get() if hasattr(self, "proto_var") else "自动"
        mapping = {"ONVIF": "onvif", "海康ISAPI": "hikvision",
                   "大华CGI": "dahua", "私有云(需授权)": "tuya"}
        if sel in mapping:
            return mapping[sel]
        info = self.onvif_info or {}
        brand = _brand_from_info(info.get("manufacturer"), info.get("model"),
                                 {}, self.url_var.get())
        # 自动：成像能力可用时优先标准 ONVIF；否则按厂家走私有协议
        if info.get("imaging_xaddr") and info.get("video_source_token"):
            return "onvif"
        return brand

    def _cam_http_base(self):
        host = self._current_host()
        if not host:
            return ""
        return "http://%s" % host

    def _imaging_refresh_private(self, proto, status_var):
        base = self._cam_http_base()
        u, p = self.user_var.get().strip(), self.pwd_var.get()
        if not base:
            status_var.set("无法解析摄像头 IP。")
            return

        def work():
            try:
                if proto == "hikvision":
                    root, raw = hik_get_image(base, u, p)
                    if root is None:
                        raise RuntimeError(raw)
                    ir = _xml_find_local(root, ("IrCutFilter", "IRCutFilter"))
                    fl = _xml_find_local(root, ("Flicker", "AntiFlicker"))
                    irv = (ir.text or "").strip() if ir is not None else "未知"
                    flv = (fl.text or "").strip() if fl is not None else "未知"
                    msg = "当前：红外滤光=%s；抗闪烁=%s（海康ISAPI）" % (irv, flv)
                elif proto == "dahua":
                    st, txt = dahua_get_config(base, u, p, "VideoIn")
                    if st != 200:
                        raise RuntimeError("HTTP %s" % st)
                    _k, irv = dahua_find_key(
                        txt, ("VideoIn[0].IrCutFilter", "VideoIn[0].NightVision"))
                    _k2, flv = dahua_find_key(txt, ("VideoIn[0].AntiFlicker",))
                    msg = "当前：红外=%s；抗闪烁=%s（大华CGI）" % (
                        irv or "未知", flv or "未知")
                else:
                    msg = "厂商私有云控制需授权（见“更多”面板说明）。"
                self.after(0, lambda: status_var.set(msg))
            except Exception as e:
                self.after(0, lambda: status_var.set("读取失败：%s" % e))

        threading.Thread(target=work, daemon=True).start()

    def _imaging_apply_private(self, proto, ircut, flicker, status):
        base = self._cam_http_base()
        u, p = self.user_var.get().strip(), self.pwd_var.get()
        if not base:
            if status:
                status.set("无法解析摄像头 IP。")
            return

        def work():
            try:
                if proto == "hikvision":
                    if ircut:
                        val = {"AUTO": "auto", "ON": "on", "OFF": "off"}.get(
                            ircut, ircut.lower())
                        ok, msg = hik_set_image_field(
                            base, u, p, ("IrCutFilter", "IRCutFilter"), val)
                        if not ok:
                            raise RuntimeError(msg)
                    if flicker:
                        val = {"50Hz": "50Hz", "60Hz": "60Hz", "Off": "off"}.get(
                            flicker, flicker)
                        ok, msg = hik_set_image_field(
                            base, u, p, ("Flicker", "AntiFlicker"), val)
                        if not ok:
                            raise RuntimeError(msg)
                elif proto == "dahua":
                    if ircut:
                        val = {"AUTO": "auto", "ON": "on", "OFF": "off"}.get(
                            ircut, ircut.lower())
                        st, txt = dahua_get_config(base, u, p, "VideoIn")
                        key, _v = dahua_find_key(
                            txt, ("VideoIn[0].IrCutFilter", "VideoIn[0].NightVision"))
                        key = key or "VideoIn[0].IrCutFilter"
                        ok, msg = dahua_set_config(base, u, p, key, val)
                        if not ok:
                            raise RuntimeError(msg)
                    if flicker:
                        val = {"50Hz": "50Hz", "60Hz": "60Hz", "Off": "off"}.get(
                            flicker, flicker)
                        st, txt = dahua_get_config(base, u, p, "VideoIn")
                        key, _v = dahua_find_key(txt, ("VideoIn[0].AntiFlicker",))
                        key = key or "VideoIn[0].AntiFlicker"
                        ok, msg = dahua_set_config(base, u, p, key, val)
                        if not ok:
                            raise RuntimeError(msg)
                else:
                    raise RuntimeError(
                        "厂商私有云协议需要对应云 AccessID/Secret 或设备 local key"
                        "（如涂鸦云），当前未配置，无法直接下发。")
                if status:
                    self.after(0, lambda: status.set("已下发，正在刷新…"))
                self.after(600, lambda: self._imaging_refresh(status))
            except Exception as e:
                if status:
                    self.after(0, lambda: status.set("设置失败：%s" % e))

        threading.Thread(target=work, daemon=True).start()

    def _toggle_imaging_panel(self, panel, title):
        if panel.winfo_ismapped():
            panel.place_forget()
            return

        def show(info):
            if not info or not info.get("imaging_xaddr") or not info.get("video_source_token"):
                messagebox.showinfo(
                    title,
                    "未获取到成像(Imaging)服务或视频源。\n"
                    "可能需要账号密码、设备不支持，或该功能由厂商私有协议提供。",
                    parent=self)
                return
            self._show_overlay(panel, "sw", 8, -52)
            self.img_status_var.set("正在读取当前设置…")
            self._imaging_refresh(self.img_status_var)

        self._ensure_onvif(show)

    def toggle_night_panel(self):
        self._toggle_imaging_panel(self.night_panel, "红外夜视")

    def toggle_flicker_panel(self):
        self._toggle_imaging_panel(self.flicker_panel, "抗闪烁")

    def _imaging_refresh(self, status_var):
        proto = self._active_proto()
        if proto in ("hikvision", "dahua"):
            self._imaging_refresh_private(proto, status_var)
            return
        info = self.onvif_info
        if not info:
            return
        u, p = self.user_var.get().strip(), self.pwd_var.get()

        def work():
            try:
                el = onvif_imaging_get(info["imaging_xaddr"],
                                       info["video_source_token"], u, p, 5)
                ircut = flicker = ""
                flicker_present = False
                if el is not None:
                    for c in el.iter():
                        ln = _onvif_localname(c.tag)
                        if ln == "IrCutFilter" and c.text:
                            ircut = c.text.strip()
                        elif ln == "Flicker":
                            flicker_present = True
                            if c.text:
                                flicker = c.text.strip()
                self._flicker_supported = flicker_present
                self.after(0, lambda: status_var.set(
                    "当前：红外滤光=%s；抗闪烁=%s" % (ircut or "未知", flicker or "未开放")))
            except Exception as e:
                self.after(0, lambda: status_var.set("读取失败：%s" % e))

        threading.Thread(target=work, daemon=True).start()

    def _imaging_apply(self, ircut=None, flicker=None, status=None):
        proto = self._active_proto()
        if proto in ("hikvision", "dahua"):
            if status is None:
                status = getattr(self, "img_status_var", None)
            self._imaging_apply_private(proto, ircut, flicker, status)
            return
        info = self.onvif_info
        if not info:
            return
        if status is None:
            status = getattr(self, "img_status_var", None)
        # ONVIF 未声明 Flicker 时不盲目下发（部分方案把抗闪烁放在私有协议）
        if flicker and getattr(self, "_flicker_supported", True) is False:
            msg = ("该机型 ONVIF 未开放抗闪烁(Flicker)。可在上方“控制协议”切换为"
                   "海康ISAPI/大华CGI 尝试，或使用摄像头官方 App 设置。")
            if status:
                status.set(msg)
            self.log(msg, "warn")
            return
        u, p = self.user_var.get().strip(), self.pwd_var.get()
        if status:
            status.set("正在下发设置…")

        def work():
            try:
                el = onvif_imaging_get(info["imaging_xaddr"],
                                       info["video_source_token"], u, p, 5)
                if el is None:
                    raise RuntimeError("设备未返回成像设置")
                ok, res = imaging_apply(el, ircut, flicker)
                if not ok:
                    raise RuntimeError(res)
                onvif_imaging_set(info["imaging_xaddr"],
                                  info["video_source_token"], res, u, p, 5)
                self.after(0, lambda: self.log(
                    "成像设置已更新（红外=%s，抗闪烁=%s）。" % (
                        ircut or "不变", flicker or "不变"), "ok"))
                if status:
                    self.after(0, lambda: status.set("已下发，正在刷新…"))
                    self.after(600, lambda: self._imaging_refresh(status))
            except Exception as e:
                self.after(0, lambda: self.log("成像设置失败：%s" % e, "err"))
                if status:
                    self.after(0, lambda: status.set("设置失败：%s" % e))

        threading.Thread(target=work, daemon=True).start()

    # ---------------- 移动侦测 / 追踪 / TF 回放 ----------------
    def toggle_feat_panel(self):
        if self.feat_panel.winfo_ismapped():
            self.feat_panel.place_forget()
            return
        self._show_overlay(self.feat_panel, "sw", 8, -52)
        if not getattr(self, "_feat_inited", False):
            self._feat_inited = True
            self._feat_append(
                self.feat_log,
                "夜视/移动报警监听/云台/录像拍照/音频监听已可用；"
                "移动追踪、TF回放、抗闪烁等若标准ONVIF不支持，"
                "请切换海康/大华协议或使用官方App。")
            info = self.onvif_info or {}
            if info:
                self._feat_append(
                    self.feat_log,
                    "ONVIF 服务：事件=%s；录像=%s；回放=%s。" % (
                        "有" if info.get("events_xaddr") else "无",
                        "有" if info.get("recording_xaddr") else "无",
                        "有" if info.get("replay_xaddr") else "无"))

    def _feat_append_async(self, logbox, msg):
        try:
            self.after(0, lambda: self._feat_append(logbox, msg))
        except Exception:
            pass

    def _feat_append(self, logbox, msg):
        try:
            ts = datetime.datetime.now().strftime("%H:%M:%S")
            logbox.insert("end", "[%s] %s\n" % (ts, msg))
            logbox.see("end")
        except Exception:
            pass

    def _feat_probe(self, logbox):
        info = self.onvif_info
        if not info:
            self._feat_append(logbox, "尚未完成 ONVIF 探测，请先连接摄像头。")
            return
        u, p = self.user_var.get().strip(), self.pwd_var.get()

        def work():
            if info.get("events_xaddr"):
                try:
                    body = ('<tev:GetEventProperties '
                            'xmlns:tev="http://www.onvif.org/ver10/events/wsdl"/>')
                    xml = _onvif_soap_post(info["events_xaddr"],
                                           _onvif_envelope(body, u, p), 5)
                    motion = "Motion" in xml
                    self._feat_append_async(
                        logbox, "事件服务可访问；是否含移动侦测规则类型：%s。"
                                % ("是" if motion else "未在属性中发现 Motion 类型"))
                except Exception as e:
                    self._feat_append_async(logbox, "事件服务读取失败：%s" % e)
            else:
                self._feat_append_async(logbox, "设备未声明 Events 服务。")
            if info.get("recording_xaddr"):
                try:
                    body = ('<trc:GetRecordings '
                            'xmlns:trc="http://www.onvif.org/ver10/recording/wsdl"/>')
                    xml = _onvif_soap_post(info["recording_xaddr"],
                                           _onvif_envelope(body, u, p), 5)
                    toks = []
                    root = ET.fromstring(xml)
                    for e in root.iter():
                        if _onvif_localname(e.tag) == "RecordingToken":
                            toks.append(e.text)
                    self._feat_append_async(
                        logbox, "录像服务可访问，录像轨道：%d 个%s。" % (
                            len(toks), ("（%s）" % "、".join(toks[:3])) if toks else ""))
                except Exception as e:
                    self._feat_append_async(logbox, "录像服务读取失败：%s" % e)
            else:
                self._feat_append_async(logbox, "设备未声明 Recording 服务。")

        threading.Thread(target=work, daemon=True).start()

    def _feat_motion(self, logbox):
        proto = self._active_proto()
        base = self._cam_http_base()
        u = self.user_var.get().strip()
        p = self.pwd_var.get()
        if proto == "hikvision" and base:
            self._feat_append(logbox, "正在读取海康移动侦测状态…")

            def work():
                enabled = None
                try:
                    url = base + "/ISAPI/System/Video/inputs/channels/1/motionDetection"
                    st, txt, _h = http_digest_request("GET", url, u, p)
                    if st == 200:
                        root = ET.fromstring(txt)
                        el = _xml_find_local(root, ("enabled", "Enabled"))
                        if el is not None and (el.text or "").strip():
                            enabled = el.text.strip().lower() == "true"
                except Exception:
                    enabled = None
                self.after(0, lambda: self._motion_ask(
                    logbox, "海康ISAPI", base, u, p, enabled))

            threading.Thread(target=work, daemon=True).start()
            return
        if proto == "dahua" and base:
            self._feat_append(logbox, "正在读取大华移动侦测状态…")

            def work():
                enabled = None
                try:
                    st, txt = dahua_get_config(base, u, p, "MotionDetect")
                    if st == 200:
                        _k, v = dahua_find_key(txt, ("MotionDetect[0].Enable",))
                        if v is not None:
                            enabled = v.strip().lower() in ("true", "1", "on")
                except Exception:
                    enabled = None
                self.after(0, lambda: self._motion_ask(
                    logbox, "大华CGI", base, u, p, enabled))

            threading.Thread(target=work, daemon=True).start()
            return
        # 通用 ONVIF / 其他私有云：标准 ONVIF 通常只开放“接收报警事件”，
        # 不开放远程开关/灵敏度；这里提供可落地的移动报警实时监听。
        if self.motion_listening:
            self._motion_stop_listen(logbox)
            return
        info = self.onvif_info or {}
        ev = info.get("events_xaddr")
        if not ev:
            self._feat_append(
                logbox,
                "设备未声明 ONVIF 事件服务，无法接收移动报警。\n"
                "移动侦测的“开关/灵敏度/区域”通常由厂商私有协议或官方 App 提供；"
                "若为海康/大华，请在上方选择对应协议并填好账号密码后再点本按钮。")
            return
        u = self.user_var.get().strip()
        p = self.pwd_var.get()
        self._motion_start_listen(logbox, ev, u, p)

    def _motion_ask(self, logbox, proto_name, base, u, p, enabled):
        state = "开启" if enabled is True else ("关闭" if enabled is False else "未知")
        ans = messagebox.askyesnocancel(
            "移动侦测",
            "当前移动侦测：%s。\n\n“是”=开启，“否”=关闭，“取消”=不操作。" % state,
            parent=self)
        if ans is None:
            return
        enable = bool(ans)
        self._feat_append(logbox, "正在下发移动侦测%s…" % ("开启" if enable else "关闭"))

        def work():
            try:
                if proto_name == "海康ISAPI":
                    ok, msg = hik_set_motion(base, u, p, enable)
                else:
                    ok, msg = dahua_set_config(
                        base, u, p, "MotionDetect[0].Enable",
                        "true" if enable else "false")
                self.after(0, lambda: self._feat_append(logbox, msg))
            except Exception as e:
                self.after(0, lambda: self._feat_append(logbox, "下发失败：%s" % e))

        threading.Thread(target=work, daemon=True).start()

    def _motion_start_listen(self, logbox, events_url, user, pwd):
        self.motion_listening = True
        self.motion_alert_count = 0
        try:
            self.btn_motion.configure(text="■ 停止监听", bg="#dc2626")
        except Exception:
            pass
        self._feat_append(
            logbox,
            "正在建立 ONVIF 事件订阅，监听移动报警…（仅接收设备上报，不能远程开关侦测）")

        def worker():
            sub = ""
            fails = 0
            while self.motion_listening:
                try:
                    if not sub:
                        sub = onvif_event_subscribe(events_url, user, pwd, 120)
                        self.motion_sub_url = sub
                        self._feat_append_async(logbox, "事件订阅已建立，等待移动报警…")
                    msgs = onvif_event_pull(sub, user, pwd, 25, 10)
                    for topic, state in msgs:
                        low = topic.lower()
                        if "motion" in low or "cellmotion" in low:
                            self.after(
                                0, lambda t=topic, s=state:
                                self._on_motion_alert(logbox, t, s))
                except Exception as e:
                    msg = str(e)
                    if "ResourceUnknown" in msg or "UnknownFault" in msg or "订阅" in msg:
                        sub = ""
                        fails += 1
                        if fails <= 2:
                            self._feat_append_async(logbox, "订阅已过期，正在重建…")
                            time.sleep(1)
                            continue
                    self._feat_append_async(logbox, "移动报警监听中断：%s" % msg)
                    break
            if sub:
                onvif_event_unsubscribe(sub, user, pwd)
            self.motion_sub_url = ""
            self.after(0, self._motion_reset_btn)

        self.motion_thread = threading.Thread(target=worker, daemon=True)
        self.motion_thread.start()

    def _motion_stop_listen(self, logbox):
        self.motion_listening = False
        sub = self.motion_sub_url
        u = self.user_var.get().strip()
        p = self.pwd_var.get()
        if sub:
            threading.Thread(
                target=lambda: onvif_event_unsubscribe(sub, u, p),
                daemon=True).start()
        self.motion_sub_url = ""
        self._motion_reset_btn()
        self._feat_append(logbox, "已停止移动报警监听。")

    def _motion_reset_btn(self):
        try:
            self.btn_motion.configure(text="移动侦测", bg="#374151")
        except Exception:
            pass

    def _on_motion_alert(self, logbox, topic, state):
        now = time.time()
        if now - self._motion_last_ts < 1.5:
            return
        self._motion_last_ts = now
        if state is False:
            self._feat_append(logbox, "移动结束（设备上报）。")
            return
        self.motion_alert_count += 1
        short = topic.split("/")[-1] if "/" in topic else topic
        self._feat_append(
            logbox, "⚠ 检测到移动（第 %d 次）：%s" % (self.motion_alert_count, short))
        try:
            self.log("摄像头移动报警：%s" % short, "err")
        except Exception:
            pass

    def _feat_track(self, logbox):
        # 正式场景：摄像头是独立网络设备，标准 ONVIF/RTSP 没有追踪开关与状态接口。
        # ADB 仅为开发期临时连接安卓主板做抓包/逆向的调试手段，不是产品运行依赖；
        # 仅当恰好检测到 ADB 主板在线时，才额外用截图识别其官方 App 的当前状态。
        self._feat_append(
            logbox,
            "自动追踪属厂商私有智能功能，标准 ONVIF/RTSP 没有统一的开关或状态接口"
            "（本机 Analytics 读写均被拒）。正式使用请在摄像头官方 App 中设置，"
            "或在“控制协议”选择海康/大华后尝试对应智能接口。")
        adb, ser = self._adb_for_talk()
        if not adb or not os.path.isfile(adb) or not ser:
            self._feat_append(
                logbox,
                "未检测到临时连接的安卓主板（ADB），已跳过 App 状态读取。"
                "该读取仅用于开发调试，正常网络摄像头使用无需连接主板。")
            return
        self._feat_append(
            logbox,
            "检测到临时调试主板，正在读取其官方 App 内的追踪状态（只读，不会切换）…")
        threading.Thread(target=self._track_read_worker,
                         args=(logbox,), daemon=True).start()

    def _adb_exec_bytes(self, adb, ser, args, timeout=20):
        import subprocess as _sp
        try:
            p = _sp.run([adb, "-s", ser] + args, capture_output=True,
                        timeout=timeout,
                        creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0))
            return p.returncode, p.stdout or b"", p.stderr or b""
        except Exception as e:
            return -1, b"", str(e).encode("utf-8", "ignore")

    def _track_dump_ui(self, adb, ser):
        self._adb_shell(adb, ser,
                        "uiautomator dump /data/local/tmp/.track_ui.xml", 10)
        _rc, xml, _e = self._adb_shell(
            adb, ser, "cat /data/local/tmp/.track_ui.xml", 8)
        return xml or ""

    def _track_icon_state(self, png_bytes, box, ui_w, ui_h):
        """在功能项图标区域统计高饱和彩色像素：彩色=开启，纯灰=关闭。"""
        import io as _io
        import colorsys as _cs
        from PIL import Image as _Image
        try:
            im = _Image.open(_io.BytesIO(png_bytes)).convert("RGB")
        except Exception as e:
            return "unknown", "截图解析失败：%s" % e
        W, H = im.size
        x1, y1, x2, y2 = box
        sx = W / ui_w if ui_w else 1.0
        sy = H / ui_h if ui_h else 1.0
        # 导航栏显示时截图比 UI 根节点高几十像素，内容区仍从顶部对齐，不做纵向缩放
        if ui_h and abs(H - ui_h) <= max(40, int(0.06 * H)):
            sy = 1.0
        X1, Y1, X2, Y2 = int(x1 * sx), int(y1 * sy), int(x2 * sx), int(y2 * sy)
        iw, ih = X2 - X1, Y2 - Y1
        # 图标位于功能项上半部，文字在底部，只在图标带内滑动取最密窗口
        top = Y1 + int(ih * 0.06)
        bot = Y1 + int(ih * 0.62)
        cx = (X1 + X2) // 2
        half = max(18, int(iw * 0.17))
        win_h = max(24, int(ih * 0.34))
        best = None
        y = top
        end = max(top, bot - win_h)
        while y <= end:
            xa, xb = max(0, cx - half), min(W, cx + half)
            ya, yb = max(0, y), min(H, y + win_h)
            if yb - ya >= 10 and xb - xa >= 10:
                px = list(im.crop((xa, ya, xb, yb)).getdata())
                n = len(px)
                colored = dark = 0
                for r, g, b in px:
                    _h, s, v = _cs.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
                    if s > 0.28 and v > 0.35:
                        colored += 1
                    if v < 0.45:
                        dark += 1
                cr, dr = colored / n, dark / n
                score = colored * 2 + dark
                if best is None or score > best[0]:
                    best = (score, cr, dr)
            y += 6
        if not best:
            return "unknown", "未定位到图标区域"
        _, cr, dr = best
        if cr >= 0.03:
            return "on", "彩色像素占比 %.2f" % cr
        if dr >= 0.03:
            return "off", "灰色图标（深色线条占比 %.2f）" % dr
        return "unknown", "图标像素不足（彩色 %.2f / 深色 %.2f）" % (cr, dr)

    def _track_read_worker(self, logbox):
        import re as _re
        import xml.etree.ElementTree as _ET
        adb, ser = self._adb_for_talk()
        if not adb or not os.path.isfile(adb) or not ser:
            self._feat_append_async(
                logbox,
                "ADB 主板已断开，跳过 App 状态读取。该方式仅用于开发调试，"
                "正式网络摄像头无需连接安卓主板。")
            return
        try:
            _rc, focus, _e = self._adb_shell(
                adb, ser, "dumpsys window | grep mCurrentFocus", 6)
            if "TRCTSmartCameraPanelActivity" not in (focus or ""):
                self._feat_append_async(
                    logbox,
                    "主板当前不在摄像头预览页。请先在涂鸦 App 打开该摄像头画面，"
                    "再点“移动追踪”读取（本功能不会自动跳转或切换开关）。")
                return
            xml = self._track_dump_ui(adb, ser)
            try:
                root = _ET.fromstring(xml)
            except Exception:
                root = None
            # 功能面板未展开时，仅点“功能”tab 展开（导航动作，不改变任何开关）
            if root is not None and "tuya_ipc_more_tracking" not in xml:
                xy = None
                for n in root.iter("node"):
                    if (n.get("text") or "").strip() == "功能":
                        m = _re.search(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]",
                                       n.get("bounds") or "")
                        if m:
                            x1, y1, x2, y2 = map(int, m.groups())
                            xy = ((x1 + x2) // 2, (y1 + y2) // 2)
                            break
                if xy is None:
                    xy = (1728, 1016)
                self._adb_shell(adb, ser, "input tap %d %d" % xy, 6)
                time.sleep(1.8)
                xml = self._track_dump_ui(adb, ser)
                try:
                    root = _ET.fromstring(xml)
                except Exception:
                    root = None
            if root is None:
                self._feat_append_async(logbox,
                                        "无法解析主板界面（uiautomator 抓取失败），请重试。")
                return
            track_b = None
            ui_w = ui_h = 0
            first = None
            for n in root.iter("node"):
                if first is None:
                    first = n
                desc = n.get("content-desc") or ""
                if desc == "tuya_ipc_more_tracking" or \
                        desc.startswith("tuya_ipc_more_tracking"):
                    m = _re.search(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]",
                                  n.get("bounds") or "")
                    if m:
                        track_b = tuple(map(int, m.groups()))
            if first is not None:
                m = _re.search(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]",
                               first.get("bounds") or "")
                if m:
                    ui_w, ui_h = int(m.group(3)), int(m.group(4))
            if not track_b:
                self._feat_append_async(
                    logbox,
                    "当前界面没有“移动追踪”功能项（功能面板可能未展开或布局不同）。"
                    "请在涂鸦 App 摄像头页底部点“功能”展开后重试。")
                return
            rc, png, err = self._adb_exec_bytes(
                adb, ser, ["exec-out", "screencap", "-p"], 20)
            if rc != 0 or not png or png[:8] != b"\x89PNG\r\n\x1a\n":
                self._feat_append_async(
                    logbox, "主板截图失败：%s"
                            % (err.decode("utf-8", "ignore") or "未知错误"))
                return
            state, detail = self._track_icon_state(png, track_b, ui_w, ui_h)
            if state == "on":
                self._feat_append_async(
                    logbox,
                    "移动追踪：当前为【开启】（功能面板图标彩色高亮）。"
                    "仅读取状态，未做任何切换。")
            elif state == "off":
                self._feat_append_async(
                    logbox,
                    "移动追踪：当前为【关闭】（功能面板图标为灰色）。"
                    "仅读取状态，未做任何切换。")
            else:
                self._feat_append_async(
                    logbox,
                    "未能从图标可靠识别开关状态（%s）。可在主板涂鸦 App 的"
                    "“功能”面板直接查看；标准 ONVIF 不提供该私有智能功能的状态读取。"
                    % detail)
        except Exception as e:
            self._feat_append_async(logbox, "读取移动追踪状态失败：%s" % e)

    def _feat_playback(self, logbox):
        # 本机实测无 Replay/Recording 服务、RTSP 无回放轨，TF 卡回放走物理取卡最稳。
        self._feat_append(logbox,
                          "TF 卡录像建议直接取卡读取（标准 ONVIF/RTSP 无法读取卡内回放，"
                          "私有回放需厂商云授权）。操作步骤：")
        steps = [
            "先在摄像头官方 App 确认已开启“本地录像/TF 卡录像”，并等待文件写入完成；",
            "建议先断电，找到机身或镜头底座的 TF 卡槽（部分机型需掀开防尘盖或拧螺丝），取出 microSD 卡；",
            "用读卡器插入电脑，在 DCIM、record、video、MP4 等目录中按时间查找录像（多为 MP4）；",
            "把视频复制到电脑即可播放；若无法播放，可能是厂家私有封装或加密，需用官方播放器，或在 App 内回放后导出；",
            "取卡插回摄像头即可继续录像。需要时可让我批量复制、按日期整理或转码为通用 MP4。",
        ]
        for i, s in enumerate(steps, 1):
            self._feat_append(logbox, "%d）%s" % (i, s))
        info = self.onvif_info
        if not info or not info.get("replay_xaddr"):
            self._feat_append(logbox,
                              "（设备未声明 ONVIF Replay/Recording 服务，不做在线回放探测。）")
            return
        u, p = self.user_var.get().strip(), self.pwd_var.get()

        def work():
            try:
                body = ('<trp:GetReplayConfigurations '
                        'xmlns:trp="http://www.onvif.org/ver10/replay/wsdl"/>')
                xml = _onvif_soap_post(info["replay_xaddr"],
                                       _onvif_envelope(body, u, p), 5)
                self._feat_append_async(
                    logbox, "回放服务可访问（返回 %d 字节）。完整“选片段→软件内播放”"
                            "将在确认录像轨道后接入。" % len(xml))
            except Exception as e:
                self._feat_append_async(logbox, "回放服务访问失败：%s" % e)

        threading.Thread(target=work, daemon=True).start()

    # ---------------- 音频监听 / ADB 按住对讲 ----------------
    def _audio_rtsp_url(self):
        url = getattr(self, "_last_url", "") or ""
        if not url or "://" not in url:
            url = self._build_url()
        return url

    def toggle_audio(self):
        if self.audio_listening:
            self._audio_stop()
            return
        url = self._audio_rtsp_url()
        if not url or "://" not in url:
            messagebox.showinfo("提示", "请先连接摄像头视频流，再开启监听。",
                                parent=self)
            return
        self._audio_start(url)

    def _audio_start(self, url):
        try:
            import queue as _queue
            import subprocess as _sp
            import numpy as _np
            import sounddevice as _sd
            import imageio_ffmpeg
        except Exception as e:
            messagebox.showerror("无法开启监听", "缺少音频组件：%s" % e,
                                 parent=self)
            return
        try:
            ff = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception as e:
            messagebox.showerror("无法开启监听", "未找到 ffmpeg：%s" % e,
                                 parent=self)
            return
        self._audio_q = _queue.Queue(maxsize=64)
        self.audio_listening = True
        self.btn_audio.configure(text="🔊 监听中", bg="#16a34a")
        self.log("正在建立音频监听（RTSP 音频轨）…", "dim")

        def reader():
            proc = None
            try:
                cmd = [ff, "-rtsp_transport", "tcp", "-i", url,
                       "-vn", "-ac", "1", "-ar", "16000",
                       "-f", "s16le", "-acodec", "pcm_s16le", "-"]
                proc = _sp.Popen(
                    cmd, stdout=_sp.PIPE, stderr=_sp.DEVNULL,
                    creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0))
                self._audio_proc = proc
                while self.audio_listening:
                    chunk = proc.stdout.read(4096)
                    if not chunk:
                        break
                    try:
                        self._audio_q.put(chunk, timeout=0.2)
                    except Exception:
                        try:
                            self._audio_q.get_nowait()
                            self._audio_q.put_nowait(chunk)
                        except Exception:
                            pass
            except Exception as e:
                self.after(0, lambda: self.log("音频读取失败：%s" % e, "err"))
            finally:
                if proc is not None:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                self.after(0, self._audio_on_exit)

        def callback(outdata, frames, time_info, status):
            need = frames * 2
            buf = b""
            while len(buf) < need:
                try:
                    buf += self._audio_q.get_nowait()
                except Exception:
                    break
            if len(buf) < need:
                buf = buf.ljust(need, b"\x00")
            try:
                outdata[:] = _np.frombuffer(buf[:need], dtype=_np.int16)
            except Exception:
                outdata[:] = 0

        try:
            self._audio_stream = _sd.RawOutputStream(
                samplerate=16000, channels=1, dtype="int16",
                blocksize=320, callback=callback)
            self._audio_stream.start()
        except Exception as e:
            self.audio_listening = False
            self.btn_audio.configure(text="🔊 监听", bg="#374151")
            messagebox.showerror("无法播放声音",
                                 "音频输出设备打开失败：%s" % e, parent=self)
            return
        self._audio_thread = threading.Thread(target=reader, daemon=True)
        self._audio_thread.start()
        self.log("音频监听已开启（仅收听摄像头声音；双向说话请用“按住对讲”）。",
                 "ok")

    def _audio_on_exit(self):
        self.audio_listening = False
        try:
            self.btn_audio.configure(text="🔊 监听", bg="#374151")
        except Exception:
            pass

    def _audio_stop(self):
        self.audio_listening = False
        proc = self._audio_proc
        self._audio_proc = None
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass
        st = self._audio_stream
        self._audio_stream = None
        if st is not None:
            try:
                st.stop()
                st.close()
            except Exception:
                pass
        try:
            self.btn_audio.configure(text="🔊 监听", bg="#374151")
        except Exception:
            pass
        self.log("已停止音频监听。", "dim")

    def _adb_for_talk(self):
        adb = getattr(self.app, "adb_path", "") or ""
        ser = ""
        try:
            ser = self.app.current_serial() or ""
        except Exception:
            ser = ""
        return adb, ser

    def _adb_shell(self, adb, ser, cmd, timeout=8):
        import subprocess as _sp
        try:
            p = _sp.run([adb, "-s", ser, "shell", cmd],
                        capture_output=True, text=True, timeout=timeout,
                        creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0))
            return p.returncode, p.stdout or "", p.stderr or ""
        except Exception as e:
            return -1, "", str(e)

    def _talk_press(self, event=None):
        if self.talking:
            return
        adb, ser = self._adb_for_talk()
        if not adb or not os.path.isfile(adb) or not ser:
            messagebox.showwarning(
                "无法对讲",
                "未检测到已连接的安卓主板（ADB）。\n\n"
                "请先在主界面连接主板，并在主板的涂鸦 App 中打开该摄像头预览，"
                "再按住本按钮说话。", parent=self)
            return
        self.talking = True
        self._talk_token += 1
        token = self._talk_token
        self._talk_down_ev = threading.Event()
        try:
            self.btn_talk.configure(text="🎤 松开结束", bg="#dc2626")
        except Exception:
            pass
        self.log("正在通过主板涂鸦 App 建立对讲…", "dim")
        threading.Thread(target=self._talk_down_worker,
                         args=(adb, ser, token), daemon=True).start()

    def _talk_down_worker(self, adb, ser, token):
        try:
            rc, out, _err = self._adb_shell(
                adb, ser, "dumpsys window | grep mCurrentFocus", 6)
            if "TRCTSmartCameraPanelActivity" not in (out or ""):
                self.after(0, lambda: self._talk_fail(
                    "主板当前不在摄像头预览页，请先在涂鸦 App 打开该摄像头画面。"))
                return
            xy = self._resolve_talk_xy(adb, ser)
            if token != self._talk_token or not self.talking:
                return
            x, y = xy
            rc, _out, err = self._adb_shell(
                adb, ser, "input motionevent DOWN %d %d" % (x, y), 8)
            if rc != 0:
                self.after(0, lambda: self._talk_fail(
                    "模拟按下失败：%s" % (err or "未知错误")))
                return
            self.after(0, lambda: self.log("对讲中：松开按钮结束。", "ok"))
        finally:
            if self._talk_down_ev is not None:
                self._talk_down_ev.set()

    def _talk_release(self, event=None):
        if not self.talking:
            return
        self.talking = False
        self._talk_token += 1
        ev = self._talk_down_ev
        try:
            self.btn_talk.configure(text="🎤 按住对讲", bg="#374151")
        except Exception:
            pass
        adb, ser = self._adb_for_talk()
        if adb and ser:
            threading.Thread(target=self._talk_up_worker,
                             args=(adb, ser, ev), daemon=True).start()
        self.log("结束对讲。", "dim")

    def _talk_up_worker(self, adb, ser, ev):
        if ev is not None:
            ev.wait(timeout=3)
        try:
            xy = self._talk_xy or (960, 689)
            self._adb_shell(
                adb, ser, "input motionevent UP %d %d" % xy, 8)
        except Exception:
            pass

    def _talk_fail(self, msg):
        self.talking = False
        self._talk_token += 1
        try:
            self.btn_talk.configure(text="🎤 按住对讲", bg="#374151")
        except Exception:
            pass
        self.log(msg, "err")
        try:
            messagebox.showwarning("对讲失败", msg, parent=self)
        except Exception:
            pass

    def _resolve_talk_xy(self, adb, ser):
        # 30 秒内复用坐标；优先用 uiautomator 定位涂鸦“按住说话”按钮
        import re as _re
        now = time.time()
        if self._talk_xy and now - self._talk_coord_ts < 30:
            return self._talk_xy
        xy = (960, 689)  # 1920x1024 实测热区
        try:
            self._adb_shell(
                adb, ser,
                "uiautomator dump /data/local/tmp/.talk_ui.xml", 10)
            _rc, xml, _e = self._adb_shell(
                adb, ser, "cat /data/local/tmp/.talk_ui.xml", 8)
            if xml and "tuya_ipc_talk" in xml:
                import xml.etree.ElementTree as _ET
                root = _ET.fromstring(xml)
                for node in root.iter("node"):
                    desc = node.get("content-desc") or ""
                    if desc.startswith("tuya_ipc_talk"):
                        b = node.get("bounds") or ""
                        m = _re.search(
                            r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", b)
                        if m:
                            x1, y1, x2, y2 = map(int, m.groups())
                            xy = ((x1 + x2) // 2, (y1 + y2) // 2)
                            break
        except Exception:
            pass
        self._talk_xy = xy
        self._talk_coord_ts = now
        return xy

    # ---------------- 关闭 ----------------
    def on_close(self):
        try:
            self.running = False
            self.motion_listening = False
            try:
                if self.audio_listening:
                    self._audio_stop()
            except Exception:
                pass
            try:
                if self.talking:
                    self.talking = False
                    _adb, _ser = self._adb_for_talk()
                    if _adb and _ser:
                        _xy = self._talk_xy or (960, 689)
                        threading.Thread(
                            target=lambda: self._adb_shell(
                                _adb, _ser,
                                "input motionevent UP %d %d" % _xy),
                            daemon=True).start()
            except Exception:
                pass
            try:
                self._ptz_stop()
            except Exception:
                pass
            self._stop_writer(finalize=True)
            cap = self.cap
            if cap is not None:
                cap.release()
        except Exception:
            pass
        for job in (self.tick_job, self._stat_job):
            if job:
                try:
                    self.after_cancel(job)
                except Exception:
                    pass
        self.destroy()


# ----------------------------------------------------------------------------
# 无线配对码窗口（Android 11+：adb pair 配对端口 + 6 位码，成功后 connect）
# ----------------------------------------------------------------------------
class PairWindow(tk.Toplevel):
    def __init__(self, master, adb_path, default_ip=""):
        super().__init__(master)
        self.app = master
        self.adb = adb_path
        self.title("无线配对码调试（Android 11+）")
        self.configure(bg="#dde5ee")
        self.geometry("580x480")
        self.minsize(540, 440)
        self.busy = False

        box = ttk.Frame(self, padding=12)
        box.pack(fill="both", expand=True)

        tip = ("在主板上进入「设置 → 系统 → 开发者选项 → 无线调试」，"
               "点「使用配对码配对设备」，把弹窗里的 IP、配对端口和 6 位配对码填入下方。"
               "注意：配对端口与无线调试主界面的连接端口通常不是同一个。")
        ttk.Label(box, text=tip, wraplength=540, justify="left",
                  foreground="#475569").pack(anchor="w")

        form = ttk.Frame(box)
        form.pack(fill="x", pady=(12, 0))
        ttk.Label(form, text="配对 IP").grid(row=0, column=0, sticky="w", pady=4)
        self.ip_var = tk.StringVar(value=default_ip)
        ttk.Entry(form, textvariable=self.ip_var, width=16).grid(
            row=0, column=1, sticky="w", padx=6)
        ttk.Label(form, text="配对端口").grid(row=0, column=2, sticky="w")
        self.pair_port_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.pair_port_var, width=9).grid(
            row=0, column=3, sticky="w", padx=6)

        ttk.Label(form, text="配对码").grid(row=1, column=0, sticky="w", pady=4)
        self.code_var = tk.StringVar()
        code_ent = ttk.Entry(form, textvariable=self.code_var, width=16,
                             font=("Consolas", 12))
        code_ent.grid(row=1, column=1, sticky="w", padx=6)
        ttk.Label(form, text="6 位数字，有时效；配对成功后请尽快连接",
                  foreground="#8a97a8").grid(row=1, column=2, columnspan=2, sticky="w")

        ttk.Label(form, text="连接端口").grid(row=2, column=0, sticky="w", pady=4)
        self.conn_port_var = tk.StringVar(value="5555")
        ttk.Entry(form, textvariable=self.conn_port_var, width=9).grid(
            row=2, column=1, sticky="w", padx=6)
        ttk.Label(form, text="无线调试主界面显示的端口；配对成功后自动连接（部分主板为 5555）",
                 foreground="#8a97a8", wraplength=470, justify="left").grid(
            row=3, column=0, columnspan=4, sticky="w", pady=(0, 2))

        btns = ttk.Frame(box)
        btns.pack(fill="x", pady=(12, 0))
        self.btn_pair = ttk.Button(btns, text="配对并连接",
                                   command=lambda: self._start(True))
        self.btn_pair.pack(side="left")
        ttk.Button(btns, text="仅配对",
                   command=lambda: self._start(False)).pack(side="left", padx=6)
        ttk.Button(btns, text="关闭", command=self.destroy).pack(side="right")

        logf = ttk.LabelFrame(box, text="执行结果", padding=6)
        logf.pack(fill="both", expand=True, pady=(10, 0))
        self.logbox = tk.Text(logf, height=9, bg="#eef2f7", fg="#334155",
                              font=("Consolas", 9), relief="flat", padx=6, pady=4)
        self.logbox.pack(fill="both", expand=True)
        self.logbox.tag_config("ok", foreground="#15803d")
        self.logbox.tag_config("err", foreground="#dc2626")
        self.logbox.tag_config("warn", foreground="#b45309")
        self.logbox.configure(state="disabled")

        self.protocol("WM_DELETE_WINDOW", self.destroy)
        code_ent.focus_set()

    def log(self, text, tag=None):
        def _do():
            try:
                if not self.winfo_exists():
                    return
                self.logbox.configure(state="normal")
                self.logbox.insert("end", text + "\n", tag)
                self.logbox.see("end")
                self.logbox.configure(state="disabled")
            except tk.TclError:
                pass
        try:
            self.after(0, _do)
        except tk.TclError:
            pass

    def _set_busy(self, busy):
        self.busy = busy
        try:
            self.btn_pair.configure(state="disabled" if busy else "normal")
        except tk.TclError:
            pass

    def _start(self, and_connect):
        if self.busy:
            return
        ip = self.ip_var.get().strip()
        pp = self.pair_port_var.get().strip()
        code = self.code_var.get().strip()
        cp = self.conn_port_var.get().strip() or "5555"
        if not ip:
            messagebox.showwarning("提示", "请输入配对 IP，例如 192.168.9.28", parent=self)
            return
        if not pp.isdigit():
            messagebox.showwarning("提示", "请输入配对弹窗里的配对端口（纯数字）。", parent=self)
            return
        if not (code.isdigit() and len(code) == 6):
            messagebox.showwarning("提示", "请输入 6 位数字配对码。", parent=self)
            return
        if not cp.isdigit():
            messagebox.showwarning("提示", "连接端口应为数字。", parent=self)
            return
        self._set_busy(True)
        self.log("开始配对 %s:%s …" % (ip, pp))
        threading.Thread(target=self._worker,
                         args=(ip, pp, code, cp, and_connect), daemon=True).start()

    def _worker(self, ip, pp, code, cp, and_connect):
        try:
            rc, out, err = run_cmd(
                [self.adb, "pair", "%s:%s" % (ip, pp), code], timeout=30)
            msg = ((out or "") + (err or "")).strip()
            self.log(msg or ("adb pair 返回码 %s" % rc),
                     "ok" if rc == 0 else "err")
            low = msg.lower()
            ok = rc == 0 and ("successfully paired" in low or "paired" in low)
            if not ok:
                self.log("配对失败：请确认配对码未过期、配对端口正确、"
                         "电脑与主板在同一网段，且无线调试已开启。", "err")
                return
            self.log("配对成功。", "ok")
            if and_connect:
                addr = "%s:%s" % (ip, cp)
                self.log("正在连接 %s …" % addr)
                rc2, out2, err2 = run_cmd(
                    [self.adb, "connect", addr], timeout=15)
                m2 = (out2 or err2 or "").strip()
                self.log(m2 or ("adb connect 返回码 %s" % rc2),
                         "ok" if rc2 == 0 and "connected" in m2.lower() else "warn")
                try:
                    self.app.refresh_devices()
                except Exception:
                    pass
        except Exception as e:
            self.log("异常：%s" % e, "err")
        finally:
            try:
                self.after(0, lambda: self._set_busy(False))
            except tk.TclError:
                pass


# ----------------------------------------------------------------------------
# 应用中文名：常见系统包内置对照；其余用 aapt 解析 APK 真实名称并缓存
# ----------------------------------------------------------------------------
PKG_CN_NAMES = {
    "android": "Android 系统框架",
    "com.android.systemui": "系统界面",
    "com.android.settings": "设置",
    "com.android.camera2": "相机",
    "com.android.camera": "相机",
    "com.android.calculator2": "计算器",
    "com.android.dialer": "电话",
    "com.android.phone": "电话服务",
    "com.android.mms": "短信",
    "com.android.messaging": "信息",
    "com.android.contacts": "联系人",
    "com.android.deskclock": "时钟",
    "com.android.calendar": "日历",
    "com.android.gallery3d": "图库",
    "com.android.music": "音乐",
    "com.android.mediaplayer": "音乐播放器",
    "com.android.videos": "视频",
    "com.android.video": "视频",
    "com.android.soundrecorder": "录音机",
    "com.android.fmradio": "收音机",
    "com.android.browser": "浏览器",
    "com.android.chrome": "Chrome 浏览器",
    "com.android.vending": "应用商店",
    "com.android.bluetooth": "蓝牙",
    "com.android.launcher3": "桌面启动器",
    "com.android.launcher": "桌面",
    "com.android.packageinstaller": "应用安装器",
    "com.android.permissioncontroller": "权限管理",
    "com.android.providers.settings": "设置存储",
    "com.android.providers.media": "媒体存储",
    "com.android.providers.downloads": "下载管理",
    "com.android.providers.downloads.ui": "下载",
    "com.android.providers.contacts": "联系人存储",
    "com.android.providers.telephony": "电话存储",
    "com.android.providers.calendar": "日历存储",
    "com.android.providers.userdictionary": "用户词典",
    "com.android.providers.blockednumber": "黑名单存储",
    "com.android.providers.appwidget": "小部件存储",
    "com.android.providers.search": "搜索",
    "com.android.providers.tv": "电视节目存储",
    "com.android.providers.partnerbookmarks": "书签",
    "com.android.externalstorage": "外部存储",
    "com.android.documentsui": "文件管理器",
    "com.android.fileexplorer": "文件管理器",
    "com.android.htmlviewer": "网页查看器",
    "com.android.bookmarkprovider": "书签提供器",
    "com.android.inputmethod.latin": "输入法",
    "com.android.webview": "WebView 内核",
    "com.google.android.webview": "WebView 内核",
    "com.android.shell": "Shell 调试",
    "com.android.development": "开发者选项",
    "com.android.adbkeyboard": "ADB 键盘",
    "com.android.stk": "SIM 卡工具包",
    "com.android.keychain": "密钥存储",
    "com.android.certinstaller": "证书安装器",
    "com.android.backupconfirm": "备份确认",
    "com.android.statementservice": "应用链接验证",
    "com.android.location.fused": "融合定位",
    "com.android.networkstack": "网络栈",
    "com.android.wifi": "WiFi 服务",
    "com.android.cellbroadcastreceiver": "小区广播",
    "com.android.emergency": "紧急信息",
    "com.android.server.telecom": "通话服务",
    "com.android.incallui": "通话界面",
    "com.android.printspooler": "打印服务",
    "com.android.captiveportallogin": "网络认证登录",
    "com.android.sharedstoragebackup": "共享存储备份",
    "com.android.traceur": "系统追踪",
    "com.android.managedprovisioning": "工作资料配置",
    "com.android.onetimeinitializer": "首次初始化",
    "com.android.proxyhandler": "代理处理",
    "com.android.cts.priv.ctsshim": "CTS 兼容层",
    "com.android.cts.ctsshim": "CTS 兼容层",
    "com.android.ext.services": "扩展服务",
    "com.android.ext.shared": "扩展共享库",
    "com.android.internal.display.cutout.emulation.corner": "刘海屏模拟(角)",
    "com.android.internal.display.cutout.emulation.double": "刘海屏模拟(双)",
    "com.android.internal.display.cutout.emulation.tall": "刘海屏模拟(高)",
    "com.android.internal.display.cutout.emulation.wide": "刘海屏模拟(宽)",
    "com.rockchip.update.service": "系统更新服务",
    "com.rockchip.rkupdateservice": "RK 升级服务",
    "com.rockchip.rockvideoplayer": "RK 视频播放器",
    "com.rockchip.ethconfig": "以太网配置",
    "com.rockchip.wifidisplay": "无线投屏",
    "com.rockchip.bt": "蓝牙服务",
    "com.rockchip.btremote": "蓝牙遥控",
    "com.rockchip.mediacenter": "媒体中心",
    "com.rockchip.gallery": "图库",
    "com.rockchip.camera": "相机",
    "com.rockchip.ota": "OTA 升级",
    "com.rockchip.factorytest": "工厂测试",
    "com.rockchip.led": "LED 控制",
    "com.rockchip.screen": "屏幕设置",
    "com.rockchip.hdmi": "HDMI 设置",
    "com.rockchip.ethernet": "以太网",
    "com.rockchip.tv": "电视应用",
    "com.rockchip.drm": "DRM 服务",
    "com.rockchip.rkdisplay": "显示服务",
    "com.rockchip.rockchip": "RK 系统服务",
    "acr.browser.barebones": "浏览器(精简版)",
}

_AAPT_CACHE = None


def find_aapt():
    """查找本机 aapt/aapt2（优先 aapt.exe），找不到返回 None。"""
    global _AAPT_CACHE
    if _AAPT_CACHE is not None:
        return _AAPT_CACHE or None
    cands = []
    roots = []
    env_sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if env_sdk:
        roots.append(env_sdk)
    roots.append(r"D:\Android\sdk")
    for root in roots:
        bt = os.path.join(root, "build-tools")
        if os.path.isdir(bt):
            for ver in os.listdir(bt):
                for exe in ("aapt.exe", "aapt2.exe"):
                    p = os.path.join(bt, ver, exe)
                    if os.path.isfile(p):
                        cands.append(p)
    for exe in ("aapt.exe", "aapt2.exe"):
        p = shutil.which(exe)
        if p:
            cands.append(p)
    aapt_exe = [p for p in cands if p.lower().endswith("aapt.exe")]
    chosen = sorted(aapt_exe or cands)[-1] if cands else ""
    _AAPT_CACHE = chosen
    return chosen or None


def base_apk_path(paths):
    """从 split APK 列表里选 base.apk（含应用名称资源）。"""
    for p in paths or []:
        if p.lower().endswith("base.apk"):
            return p
    return (paths[0] if paths else "")


def parse_apk_label(adb, serial, apk_path, aapt, timeout=180):
    """pull 单个 APK 到临时目录，用 aapt 解析中文应用名；失败返回 None。"""
    if not apk_path or not aapt:
        return None
    tmpdir = tempfile.mkdtemp(prefix="aapt_")
    local = os.path.join(tmpdir, "base.apk")
    try:
        rc, _, _ = run_cmd([adb, "-s", serial, "pull", apk_path, local],
                           timeout=timeout)
        if rc != 0 or not (os.path.exists(local) and os.path.getsize(local) > 0):
            return None
        try:
            p = subprocess.run([aapt, "dump", "badging", local],
                               capture_output=True, timeout=60)
        except Exception:
            return None
        text = p.stdout.decode("utf-8", "replace")
        if "application-label" not in text:
            text = p.stdout.decode("gbk", "replace")
        labels = re.findall(
            r"application-label(?:-([A-Za-z0-9-]+))?:'([^']*)'", text)
        zh = [v for loc, v in labels if loc and loc.lower().startswith("zh")]
        default = [v for loc, v in labels if not loc]
        name = (zh[0] if zh else (default[0] if default else "")).strip()
        return name or None
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ----------------------------------------------------------------------------
# 应用管理窗口（列出第三方/系统应用，卸载、预装停用/恢复、APK 路径与删除）
# ----------------------------------------------------------------------------
class AppManagerWindow(tk.Toplevel):
    def __init__(self, master, adb_path, serial):
        super().__init__(master)
        self.app = master
        self.adb = adb_path
        self.serial = serial
        self.title("应用管理 - %s" % serial)
        self.geometry("1000x640")
        self.minsize(860, 520)
        self.configure(bg="#dde5ee")
        self.busy = False
        self.pkgs = []          # [{"pkg","paths":[...],"sys":bool}]
        self.pkg_map = {}
        self.labels = dict(self.app.cfg.get("app_labels", {}))
        self.aapt = find_aapt()
        self._resolve_busy = False
        self._label_dirty = 0

        top = ttk.Frame(self, padding=(10, 8, 10, 4))
        top.pack(fill="x")
        ttk.Label(top, text="筛选").pack(side="left")
        self.filter_var = tk.StringVar(value="全部")
        ttk.Combobox(top, textvariable=self.filter_var, width=10, state="readonly",
                     values=["全部", "第三方", "系统预装"]).pack(side="left", padx=(4, 10))
        ttk.Label(top, text="搜索名称/包名").pack(side="left")
        self.search_var = tk.StringVar()
        ent = ttk.Entry(top, textvariable=self.search_var, width=26)
        ent.pack(side="left", padx=(4, 10))
        self.search_var.trace_add("write", lambda *_: self._render())
        ttk.Button(top, text="刷新列表", command=self.refresh).pack(side="left")
        self.stat_var = tk.StringVar(value="尚未加载")
        ttk.Label(top, textvariable=self.stat_var, foreground="#64748b").pack(side="right")

        mid = ttk.Frame(self, padding=(10, 0, 10, 4))
        mid.pack(fill="both", expand=True)
        cols = ("name", "kind", "pkg", "path")
        self.tree = ttk.Treeview(mid, columns=cols, show="headings", selectmode="extended")
        self.tree.heading("name", text="应用名称（中文）")
        self.tree.heading("kind", text="类型")
        self.tree.heading("pkg", text="包名")
        self.tree.heading("path", text="APK 安装路径（多个 split 用 ; 分隔）")
        self.tree.column("name", width=180, anchor="w")
        self.tree.column("kind", width=64, anchor="center", stretch=False)
        self.tree.column("pkg", width=250, anchor="w")
        self.tree.column("path", width=520, anchor="w")
        self.tree.tag_configure("unknown", foreground="#94a3b8")
        vsb = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(mid, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        mid.rowconfigure(0, weight=1)
        mid.columnconfigure(0, weight=1)

        op1 = ttk.Frame(self, padding=(10, 2, 10, 2))
        op1.pack(fill="x")
        self.btn_uninstall = ttk.Button(op1, text="卸载选中（普通）",
                                        command=self.uninstall_selected)
        self.btn_uninstall.pack(side="left")
        self.btn_disable = ttk.Button(op1, text="强制停用/卸载预装（--user 0）",
                                      command=self.disable_system)
        self.btn_disable.pack(side="left", padx=6)
        self.btn_restore = ttk.Button(op1, text="恢复预装（install-existing）",
                                       command=self.restore_system)
        self.btn_restore.pack(side="left")

        op2 = ttk.Frame(self, padding=(10, 0, 10, 4))
        op2.pack(fill="x")
        self.btn_copy = ttk.Button(op2, text="复制 APK 路径", command=self.copy_paths)
        self.btn_copy.pack(side="left")
        self.btn_pull = ttk.Button(op2, text="拉取 APK 到电脑", command=self.pull_apks)
        self.btn_pull.pack(side="left", padx=6)
        self.btn_delete = ttk.Button(op2, text="删除 APK 文件（root，危险）",
                                     command=self.delete_apk_files)
        self.btn_delete.pack(side="left")
        self.btn_resolve = ttk.Button(op2, text="解析选中中文名",
                                      command=self.resolve_selected)
        self.btn_resolve.pack(side="left", padx=6)

        op3 = ttk.Frame(self, padding=(10, 0, 10, 4))
        op3.pack(fill="x")
        self.btn_resolve_all = ttk.Button(
            op3, text="批量解析当前列表（最多40个，较慢）",
            command=self.resolve_visible)
        self.btn_resolve_all.pack(side="left")
        ttk.Label(op3, text="名称来自 APK 真实信息，解析后自动缓存；系统组件可先看内置对照。",
                  foreground="#64748b").pack(side="left", padx=8)

        logf = ttk.LabelFrame(self, text="执行结果", padding=6)
        logf.pack(fill="x", padx=10, pady=(2, 10))
        self.logbox = tk.Text(logf, height=7, bg="#eef2f7", fg="#334155",
                              font=("Consolas", 9), relief="flat", padx=6, pady=4)
        self.logbox.pack(fill="x")
        self.logbox.tag_config("ok", foreground="#15803d")
        self.logbox.tag_config("err", foreground="#dc2626")
        self.logbox.tag_config("warn", foreground="#b45309")
        self.logbox.configure(state="disabled")

        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.after(200, self.refresh)

    # ---------- 日志 / 状态 ----------
    def log(self, text, tag=None):
        def _do():
            try:
                if not self.winfo_exists():
                    return
                self.logbox.configure(state="normal")
                self.logbox.insert("end", text + "\n", tag)
                self.logbox.see("end")
                self.logbox.configure(state="disabled")
            except tk.TclError:
                pass
        try:
            self.after(0, _do)
        except tk.TclError:
            pass

    def _set_busy(self, busy):
        self.busy = busy
        state = "disabled" if busy else "normal"
        for b in (self.btn_uninstall, self.btn_disable, self.btn_restore,
                  self.btn_copy, self.btn_pull, self.btn_delete):
            try:
                b.configure(state=state)
            except tk.TclError:
                pass

    # ---------- 加载列表 ----------
    def refresh(self):
        if self.busy:
            return
        self._set_busy(True)
        self.stat_var.set("正在读取…")
        threading.Thread(target=self._load_worker, daemon=True).start()

    def _load_worker(self):
        try:
            rc, out, err = run_cmd(
                [self.adb, "-s", self.serial, "shell", "pm list packages -f"], timeout=40)
            paths = {}
            for line in (out or "").splitlines():
                m = re.match(r"\s*package:(.*)=([^\s]+)\s*$", line)
                if m:
                    p, pkg = m.group(1).strip(), m.group(2).strip()
                    paths.setdefault(pkg, []).append(p)
            rc2, out2, _ = run_cmd(
                [self.adb, "-s", self.serial, "shell", "pm list packages -s"], timeout=30)
            if not paths:
                # 网络抖动/设备断开可能返回空，绝不用空列表覆盖当前界面
                self.after(0, lambda: self.log(
                    "未读取到应用列表（可能网络抖动或设备断开），已保留当前列表。", "err"))
                self.after(0, lambda: self.stat_var.set("刷新失败，已保留原列表"))
                return
            sysset = set()
            for line in (out2 or "").splitlines():
                m = re.match(r"\s*package:(\S+)\s*$", line)
                if m:
                    sysset.add(m.group(1))
            pkgs = []
            for pkg, plist in paths.items():
                pkgs.append({"pkg": pkg, "paths": plist, "sys": pkg in sysset})
            pkgs.sort(key=lambda x: (not x["sys"], x["pkg"]))
            self.pkgs = pkgs
            self.pkg_map = {p["pkg"]: p for p in pkgs}
            self.after(0, self._render)
        except Exception as e:
            self.log("读取应用列表失败：%s" % e, "err")
            self.after(0, lambda: self.stat_var.set("读取失败"))
        finally:
            self.after(0, lambda: self._set_busy(False))

    def _label_of(self, pkg):
        return self.labels.get(pkg) or PKG_CN_NAMES.get(pkg) or ""

    def _render(self):
        try:
            self.tree.delete(*self.tree.get_children())
        except tk.TclError:
            return
        flt = self.filter_var.get()
        kw = self.search_var.get().strip().lower()
        shown = 0
        n3 = ns = named = 0
        for p in self.pkgs:
            if p["sys"]:
                ns += 1
            else:
                n3 += 1
            label = self._label_of(p["pkg"])
            if label:
                named += 1
            if flt == "第三方" and p["sys"]:
                continue
            if flt == "系统预装" and not p["sys"]:
                continue
            if kw and kw not in p["pkg"].lower() and kw not in label.lower():
                continue
            self.tree.insert(
                "", "end", iid=p["pkg"],
                values=(label or "—",
                        "系统" if p["sys"] else "第三方",
                        p["pkg"], "; ".join(p["paths"])),
                tags=() if label else ("unknown",))
            shown += 1
        self.stat_var.set("共%d（第三方%d/系统%d），显示%d；已识别中文名%d"
                          % (len(self.pkgs), n3, ns, shown, named))
        if not getattr(self, "_auto_started", False):
            self._auto_started = True
            self.after(400, self._auto_resolve_third)

    # ---------- 中文名称解析（aapt） ----------
    def _save_labels(self, force=False):
        # 应用名称缓存数据量小，每解析一个即落盘，避免中途关窗丢失
        try:
            self.app.cfg["app_labels"] = self.labels
            save_config(self.app.cfg)
        except Exception:
            pass

    def _update_row_label(self, pkg):
        try:
            if self.tree.exists(pkg):
                vals = list(self.tree.item(pkg, "values"))
                if vals:
                    label = self._label_of(pkg)
                    vals[0] = label or "—"
                    self.tree.item(pkg, values=vals,
                                  tags=() if label else ("unknown",))
        except tk.TclError:
            pass

    def _on_label(self, pkg, name):
        if not name:
            return
        self.labels[pkg] = name
        self._save_labels()
        self._update_row_label(pkg)

    def _set_resolve_buttons(self, enabled):
        state = "normal" if enabled else "disabled"
        for b in (self.btn_resolve, self.btn_resolve_all):
            try:
                b.configure(state=state)
            except tk.TclError:
                pass

    def _resolve_worker(self, pkgs, limit=None):
        if not self.aapt:
            self.after(0, lambda: self.log(
                "未找到 aapt，无法解析 APK 名称（可使用内置常见对照）。", "err"))
            self.after(0, self._resolve_finished)
            return
        done = 0
        for pkg in pkgs:
            if limit and done >= limit:
                break
            info = self.pkg_map.get(pkg)
            if not info:
                continue
            base = base_apk_path(info["paths"])
            if not base:
                continue
            name = parse_apk_label(self.adb, self.serial, base, self.aapt)
            if name:
                done += 1
                self.after(0, lambda p=pkg, n=name: self._on_label(p, n))
                self.after(0, lambda p=pkg, n=name: self.log("%s → %s" % (p, n), "ok"))
            else:
                self.after(0, lambda p=pkg: self.log("解析失败：%s" % p, "warn"))
        self.after(0, self._resolve_finished)

    def _resolve_finished(self):
        self._resolve_busy = False
        self._save_labels(force=True)
        self._set_resolve_buttons(True)
        self.log("名称解析完成，结果已缓存到 config.json。", "ok")

    def _auto_resolve_third(self):
        if self._resolve_busy or not self.aapt:
            return
        todo = [p["pkg"] for p in self.pkgs
                if not p["sys"] and not self._label_of(p["pkg"])]
        if not todo:
            return
        todo = todo[:8]
        self._resolve_busy = True
        self._set_resolve_buttons(False)
        self.log("正在自动解析 %d 个第三方应用名称…" % len(todo))
        threading.Thread(target=self._resolve_worker, args=(todo, None),
                         daemon=True).start()

    def resolve_selected(self):
        if self._resolve_busy:
            return
        pkgs = self.selected_pkgs()
        if not pkgs:
            messagebox.showinfo("提示", "请先选择一个或多个应用。", parent=self)
            return
        if not self.aapt:
            messagebox.showerror("缺少 aapt",
                                 "未在电脑上找到 aapt/aapt2，无法解析 APK 名称。",
                                 parent=self)
            return
        self._resolve_busy = True
        self._set_resolve_buttons(False)
        self.log("开始解析 %d 个应用名称（需从主板拉取 APK）…" % len(pkgs))
        threading.Thread(target=self._resolve_worker, args=(pkgs, None),
                         daemon=True).start()

    def resolve_visible(self):
        if self._resolve_busy:
            return
        todo = [p for p in self.tree.get_children() if not self._label_of(p)]
        if not todo:
            messagebox.showinfo("提示", "当前列表中的应用都已有中文名。", parent=self)
            return
        n = min(len(todo), 40)
        if not messagebox.askyesno(
                "批量解析名称",
                "将解析当前筛选列表中尚未命名的 %d 个应用（本次最多 %d 个）。\n"
                "需要从主板拉取 APK，可能较慢并占用网络，结果会缓存。\n\n"
                "是否继续？" % (len(todo), n), parent=self):
            return
        if not self.aapt:
            messagebox.showerror("缺少 aapt", "未找到 aapt/aapt2。", parent=self)
            return
        self._resolve_busy = True
        self._set_resolve_buttons(False)
        self.log("批量解析开始，本次最多 %d 个…" % n)
        threading.Thread(target=self._resolve_worker, args=(todo, n),
                         daemon=True).start()

    def selected_pkgs(self):
        return list(self.tree.selection())

    # ---------- 批量执行 ----------
    def _run_batch(self, title, build_argv, confirm=None, danger=False):
        pkgs = self.selected_pkgs()
        if not pkgs:
            messagebox.showinfo("提示", "请先在列表中选择一个或多个应用（可按住 Ctrl 多选）。",
                                parent=self)
            return
        if confirm:
            if not messagebox.askyesno("确认操作", confirm % len(pkgs), parent=self,
                                        icon="warning" if danger else "question"):
                return
        self._set_busy(True)
        self.log("==== %s（%d 个）====" % (title, len(pkgs)))
        try:
            threading.Thread(target=self._batch_worker,
                             args=(title, pkgs, build_argv), daemon=True).start()
        except Exception as e:
            self._set_busy(False)
            self.log("无法启动后台任务：%s" % e, "err")

    def _batch_worker(self, title, pkgs, build_argv):
        ok_n = 0
        fail_n = 0
        for pkg in pkgs:
            self.after(0, lambda p=pkg: self.log("正在处理：%s …" % p))
            try:
                argvs = build_argv(pkg)
                if isinstance(argvs, list) and argvs and isinstance(argvs[0], str):
                    argvs = [argvs]
                for argv in argvs:
                    rc, out, err = run_cmd(argv, timeout=60)
                    msg = ((out or "") + (err or "")).strip()
                    low = msg.lower()
                    good = rc == 0 and (not msg or "success" in low
                                        or "deleted" in low or "killed" in low)
                    if good:
                        ok_n += 1
                    else:
                        fail_n += 1
                    self.after(0, lambda p=pkg, m=msg, g=good, r=rc:
                               self.log("%s：%s" % (p, m or ("成功" if g else "返回码 %s" % r)),
                                        "ok" if g else "err"))
            except Exception as e:
                fail_n += 1
                self.after(0, lambda p=pkg, e=e: self.log("%s 异常：%s" % (p, e), "err"))
        self.after(0, lambda: self._finish_batch(title, len(pkgs), ok_n, fail_n))

    def _finish_batch(self, title, total, ok_n, fail_n):
        # 关键：先解除按钮禁用，再刷新列表；refresh 会短暂 busy，加载完由其 finally 恢复
        self._set_busy(False)
        if ok_n == total:
            self.log("%s完成，成功 %d/%d。" % (title, ok_n, total), "ok")
        else:
            self.log("%s完成：成功 %d，失败 %d。" % (title, ok_n, fail_n), "warn")
            if fail_n:
                self.log("提示：① 系统预装应用用“普通卸载”通常会失败，请改用"
                         "“强制停用/卸载预装（--user 0）”，该方式可通过“恢复预装”还原；"
                         "② 若错误含 offline / no devices / closed / 连接断开，"
                         "请在主界面重新连接设备后再试。", "warn")
        self.refresh()

    def uninstall_selected(self):
        def build(pkg):
            return [self.adb, "-s", self.serial, "uninstall", pkg]
        self._run_batch("普通卸载", build,
                        "确定卸载选中的 %d 个应用吗？\n第三方应用会被完整卸载；"
                        "系统预装应用通常无法用此方式卸载，请改用“强制停用/卸载预装”。")

    def disable_system(self):
        def build(pkg):
            return [self.adb, "-s", self.serial, "shell",
                    "pm uninstall --user 0 " + shlex.quote(pkg)]
        self._run_batch("强制停用/卸载预装（对当前用户）", build,
                        "将对选中的 %d 个应用执行 pm uninstall --user 0。\n"
                        "这会让预装应用在当前用户下消失（可通过“恢复预装”还原），"
                        "不会删除系统分区文件，相对安全。\n\n确定继续吗？")

    def restore_system(self):
        def build(pkg):
            return [self.adb, "-s", self.serial, "shell",
                    "cmd package install-existing " + shlex.quote(pkg)]
        self._run_batch("恢复预装", build,
                        "确定恢复选中的 %d 个预装应用吗？")

    def copy_paths(self):
        pkgs = self.selected_pkgs()
        if not pkgs:
            messagebox.showinfo("提示", "请先选择应用。", parent=self)
            return
        lines = []
        for pkg in pkgs:
            info = self.pkg_map.get(pkg)
            paths = "; ".join(info["paths"]) if info else ""
            lines.append("%s\t%s" % (pkg, paths))
        text = "\n".join(lines)
        self.clipboard_clear()
        self.clipboard_append(text)
        self.log("已复制 %d 个应用的包名与 APK 路径到剪贴板。" % len(pkgs), "ok")

    def pull_apks(self):
        pkgs = self.selected_pkgs()
        if not pkgs:
            messagebox.showinfo("提示", "请先选择应用。", parent=self)
            return
        local = filedialog.askdirectory(title="选择 APK 保存目录", parent=self)
        if not local:
            return
        self._set_busy(True)
        self.log("==== 拉取 APK 到 %s ====" % local)

        def work():
            n = 0
            for pkg in pkgs:
                info = self.pkg_map.get(pkg)
                if not info:
                    continue
                for path in info["paths"]:
                    dst = os.path.join(local, "%s_%s" % (
                        pkg.replace(".", "_"), os.path.basename(path)))
                    rc, out, err = run_cmd(
                        [self.adb, "-s", self.serial, "pull", path, dst], timeout=120)
                    msg = ((out or "") + (err or "")).strip()
                    good = rc == 0 and os.path.exists(dst)
                    if good:
                        n += 1
                    self.after(0, lambda p=path, m=msg, g=good:
                               self.log("%s -> %s" % (p, m or ("成功" if g else "失败")),
                                        "ok" if g else "err"))
            self.after(0, lambda: self.log("拉取完成，共 %d 个文件。" % n, "ok"))
            self.after(0, self._set_busy(False))
        threading.Thread(target=work, daemon=True).start()

    def delete_apk_files(self):
        pkgs = self.selected_pkgs()
        if not pkgs:
            messagebox.showinfo("提示", "请先选择应用。", parent=self)
            return
        if not messagebox.askyesno(
                "高危操作确认",
                "将直接删除选中应用在设备上的 APK 文件（需要 root/系统分区可写）。\n"
                "这不同于卸载：可能导致包管理器状态异常、应用无法更新或系统功能缺失，"
                "且部分系统分区为只读会删除失败。\n\n"
                "推荐优先使用“卸载”或“强制停用预装”。确定仍要删除文件吗？",
                parent=self, icon="warning"):
            return

        def build(pkg):
            info = self.pkg_map.get(pkg)
            if not info:
                return []
            return [[self.adb, "-s", self.serial, "shell",
                     "rm -f " + shlex.quote(p)] for p in info["paths"]]
        self._run_batch("删除 APK 文件", build, None, danger=True)


# ----------------------------------------------------------------------------
# 主窗口
# ----------------------------------------------------------------------------
class App(tk.Tk):
    @staticmethod
    def _work_area(sw, sh):
        """返回排除任务栏/侧边栏后的工作区 (left, top, right, bottom)。
        若系统 DPI 感知与 Tk 不一致导致坐标尺度不同，按比例换算到 Tk 坐标系。"""
        try:
            import ctypes

            class _RECT(ctypes.Structure):
                _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                            ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

            rc = _RECT()
            # SPI_GETWORKAREA = 0x0030
            ctypes.windll.user32.SystemParametersInfoW(
                0x0030, 0, ctypes.byref(rc), 0)
            ww, wh = rc.right - rc.left, rc.bottom - rc.top
            if ww > 0 and wh > 0 and (abs(ww - sw) > 80 or abs(wh - sh) > 80):
                sx, sy = sw / float(ww), sh / float(wh)
                return (int(rc.left * sx), int(rc.top * sy),
                        int(rc.right * sx), int(rc.bottom * sy))
            return rc.left, rc.top, rc.right, rc.bottom
        except Exception:
            return 0, 0, sw, sh

    def __init__(self):
        super().__init__()
        self.title("%s  v1.8.2" % APP_NAME)
        # 窗口标题栏 / 任务栏 / 所有子窗口统一使用财神图标
        try:
            _ico = resource_path(os.path.join("assets", "财神.ico"))
            if os.path.exists(_ico):
                # default：让之后创建的所有 Toplevel 子窗口也继承该图标
                self.iconbitmap(default=_ico)
        except Exception:
            pass
        try:
            _app_icon = self._load_caishen(256)
            if _app_icon is not None:
                self._app_icon = _app_icon
                self.iconphoto(True, _app_icon)
        except Exception:
            pass
        self.withdraw()  # 启动封面显示期间隐藏主窗
        # 按“工作区”（自动扣除任务栏/侧边栏）自适应，避免底部被任务栏遮挡
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        wl, wt, wr, wb = self._work_area(sw, sh)
        aw, ah = wr - wl, wb - wt
        # 兜底尺寸（启动后 _fit_window 会按内容精确收紧）；给标题栏/任务栏留余量
        win_w = min(1280, max(1000, int(aw * 0.82)))
        win_h = min(860, max(640, ah - 56))
        win_w = min(win_w, aw - 16)
        win_h = min(win_h, ah - 12)
        x = wl + max(0, (aw - win_w) // 2)
        y = wt + 8
        self.geometry("%dx%d+%d+%d" % (win_w, win_h, x, y))
        self.minsize(900, 600)

        self.cfg = load_config()
        self.adb_path = find_adb(self.cfg)
        self.scrcpy_path = find_scrcpy(self.cfg)

        self.q = queue.Queue()
        self.devices = []          # [{"serial","state","model"}]
        self.serial_map = {}       # 下拉显示文本 -> serial
        self.shell = None
        self.shell_wanted = False       # 是否希望终端保持连接（意外断开时自动重连）
        self.shell_retry = 0            # 自动重连次数
        self.shell_reconnect_timer = None
        self.cmd_history = []
        self.hist_index = 0
        self.cam_facing = 0          # 0=后置 1=前置（软件内记录，用于切换）
        self.scrcpy_proc = None
        self.scrcpy_log = None
        self.op_log_fp = None
        self._op_log_path = ""
        self.refreshing = False
        self.auto_timer = None

        self._setup_style()
        self._build_ui()
        self._bind_events()
        self._open_op_log()

        self._fitted = False
        self.after(100, self._poll_queue)
        self.after(300, self._auto_refresh)
        self.after(1600, self._fit_window)  # 兜底：封面异常时也能收紧
        self.after(120, lambda: self._dark_titlebar())
        self._show_splash()
        self.after(700, self._close_splash)
        self.after(9000, self._close_splash)  # 保险：异常时也不会一直卡在封面

        if not self.adb_path:
            self.log("未找到内置 adb.exe，安装包可能不完整，请重新获取完整版本。", "err")
        if not self.scrcpy_path:
            self.log("未找到内置投屏组件 scrcpy.exe，投屏功能不可用（其它功能正常）。", "warn")
        self.log("程序已启动。首次使用请先在安卓主板上开启「USB 调试」并在弹窗中允许本机调试。", "dim")

    # ---------------- 财神图 / 启动封面 ----------------
    def _load_caishen(self, size):
        """加载财神徽标并高质量缩放到 size×size，返回 PhotoImage；失败返回 None。"""
        path = resource_path(os.path.join("assets", "财神徽标.png"))
        try:
            from PIL import Image, ImageTk
            im = Image.open(path).convert("RGBA")
            im = im.resize((size, size), Image.LANCZOS)
            return ImageTk.PhotoImage(im)
        except Exception:
            try:
                return tk.PhotoImage(file=path)
            except Exception:
                return None

    def _show_splash(self):
        sp = tk.Toplevel(self)
        self._splash = sp
        sp.overrideredirect(True)
        sp.configure(bg="#fdf3e0")
        w, h = 380, 420
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        sp.geometry("%dx%d+%d+%d" % (w, h, (sw - w) // 2, (sh - h) // 2))
        sp.attributes("-topmost", True)
        img = self._load_caishen(200)
        if img:
            self._splash_img = img
            tk.Label(sp, image=img, bg="#fdf3e0").pack(pady=(36, 16))
        tk.Label(sp, text=APP_NAME, bg="#fdf3e0", fg="#b45309",
                 font=("Microsoft YaHei UI", 16, "bold")).pack(pady=(0, 6))
        tk.Label(sp, text="正在启动，请稍候…", bg="#fdf3e0", fg="#a08a5e",
                 font=("Microsoft YaHei UI", 9)).pack(side="bottom", pady=20)
        sp.update_idletasks()

    def _close_splash(self):
        try:
            sp = getattr(self, "_splash", None)
            if sp is not None and sp.winfo_exists():
                sp.destroy()
        except Exception:
            pass
        try:
            self.deiconify()
        except Exception:
            pass
        # 窗口显示、按钮完成换行后再精确收紧（只执行一次）
        if not getattr(self, "_fitted", False):
            self.after(180, self._fit_window)

    def _fit_window(self):
        """启动时按内容自然尺寸收紧窗口，消除右侧与终端上方的大片空白；
        屏幕放不下时退化为工作区大小，上方功能区滚动、终端仍固定底部。"""
        if getattr(self, "_fitted", False):
            return
        self._fitted = True
        try:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            wl, wt, wr, wb = self._work_area(sw, sh)
            aw, ah = wr - wl, wb - wt
            self.update_idletasks()

            def measure():
                self.update_idletasks()
                try:
                    self._relayout_quick()
                except Exception:
                    pass
                self.update_idletasks()
                body_w = self.body.winfo_reqwidth()
                body_h = self.body.winfo_reqheight()
                term_h = self.term_box.winfo_reqheight()
                bar_h = self.status_bar.winfo_reqheight()
                # 34 = 垂直滚动条 + body 左右内边距；26 = body/终端/状态栏间距
                return body_w, body_h, term_h, bar_h

            # 先给较宽临时宽度让快捷按钮排成多列，再按自然宽高迭代收敛
            win_w = min(1280, aw - 16)
            final_h = 800
            for _ in range(3):
                self.geometry("%dx%d" % (win_w, max(600, ah - 48)))
                body_w, body_h, term_h, bar_h = measure()
                need_w = body_w + self.body_scroll.winfo_reqwidth() + 4
                need_h = body_h + term_h + bar_h + 26
                new_w = max(900, min(need_w, aw - 16))
                final_h = max(600, min(need_h, ah - 12))
                if abs(new_w - win_w) <= 6:
                    win_w = new_w
                    break
                win_w = new_w

            # 高度按各容器“请求尺寸”精确求和（不依赖 WM 异步应用后的实际高度）
            header_h = self.header.winfo_reqheight()
            body_w, body_h, term_h, bar_h = measure()
            xscroll_h = self.body_xscroll.winfo_reqheight()
            bottom_h = self.bottom_wrap.winfo_reqheight()
            if bottom_h < term_h + bar_h:
                bottom_h = term_h + bar_h + 8
            final_h = header_h + body_h + xscroll_h + bottom_h + 2
            final_h = max(600, min(final_h, ah - 48))

            x = wl + max(0, (aw - win_w) // 2)
            y = wt + 4
            self.geometry("%dx%d+%d+%d" % (win_w, final_h, x, y))
            self.minsize(900, 600)
        except Exception:
            pass

    # ---------------- UI 构建 ----------------
    # 明亮清爽的浅色科技配色：浅蓝灰窗口底 + 白色卡片 + 柔和科技蓝
    C_BG = "#dde5ee"        # 窗口/画布底色（浅蓝灰）
    C_CARD = "#f4f7fb"      # 卡片/分组底色（柔和微灰蓝，不刺眼）
    C_INPUT = "#ffffff"    # 输入框底
    C_BORDER = "#cfdae8"    # 细边框
    C_FG = "#263247"        # 主文字
    C_MUTED = "#6b7a90"     # 次要文字
    C_ACCENT = "#2f6fed"    # 科技蓝（焦点/选中）
    C_CYAN = "#1d4ed8"      # 分组标题深蓝
    C_BAR = "#d8e1ec"       # 状态栏底
    C_HEADER = "#e2eaf5"    # 顶部标题栏
    C_GOLD = "#b45309"      # 电话（暖橙金）

    def _setup_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        default_font = ("Microsoft YaHei UI", 9)
        self.option_add("*Font", default_font)
        self.configure(bg=self.C_BG)

        style.configure(".", background=self.C_CARD, foreground=self.C_FG, font=default_font)
        style.configure("TFrame", background=self.C_CARD)
        style.configure("Bar.TFrame", background=self.C_BAR)
        style.configure("TLabel", background=self.C_CARD, foreground=self.C_FG)
        style.configure("TLabelframe", background=self.C_CARD, bordercolor=self.C_BORDER,
                         relief="solid", borderwidth=1)
        style.configure("TLabelframe.Label", background=self.C_CARD,
                        foreground=self.C_CYAN, font=("Microsoft YaHei UI", 10, "bold"))

        # 普通按钮（实际由 RoundedButton 自绘；此处仅作兜底/原生对话框）
        style.configure("TButton", background="#ffffff", foreground="#334155",
                        bordercolor="#c6d2e1", focusthickness=0,
                        padding=(12, 6), relief="raised")
        style.map("TButton",
                  background=[("active", "#e7f0fd"), ("pressed", "#d6e1f0"),
                              ("disabled", "#f2f5f9")],
                  foreground=[("active", "#1e3a5f"), ("disabled", "#9aa8ba")],
                  bordercolor=[("active", "#9db9e2")])

        # 主操作按钮（兜底样式；RoundedButton 识别 Accent 自绘渐变）
        style.configure("Accent.TButton", background="#2f6fe0", foreground="#ffffff",
                        bordercolor="#2a62c6", focusthickness=0,
                        padding=(16, 7), relief="raised",
                        font=("Microsoft YaHei UI", 9, "bold"))
        style.map("Accent.TButton",
                  background=[("active", "#3b79e9"), ("pressed", "#2354b4"),
                              ("disabled", "#b9c9e2")],
                  foreground=[("active", "#ffffff"), ("disabled", "#ffffff")])

        # 输入框 / 下拉
        style.configure("TEntry", fieldbackground=self.C_INPUT, foreground=self.C_FG,
                        bordercolor="#c6d2e1", insertcolor=self.C_ACCENT, padding=4)
        style.map("TEntry", bordercolor=[("focus", self.C_ACCENT)],
                  lightcolor=[("focus", self.C_ACCENT)], darkcolor=[("focus", self.C_ACCENT)])
        style.configure("TCombobox", fieldbackground=self.C_INPUT, background="#ffffff",
                        foreground=self.C_FG, bordercolor="#c6d2e1",
                        arrowcolor=self.C_MUTED, padding=3)
        style.map("TCombobox",
                  fieldbackground=[("readonly", self.C_INPUT)],
                  foreground=[("readonly", self.C_FG)],
                  bordercolor=[("focus", self.C_ACCENT)],
                  selectbackground=[("readonly", "#dbeafe")],
                  selectforeground=[("readonly", "#1e3a8a")])
        self.option_add("*TCombobox*Listbox.background", self.C_INPUT)
        self.option_add("*TCombobox*Listbox.foreground", self.C_FG)
        self.option_add("*TCombobox*Listbox.selectBackground", "#dbeafe")
        self.option_add("*TCombobox*Listbox.selectForeground", "#1e3a8a")

        # 顶部菜单按钮
        style.configure("Menu.TMenubutton", background="#e3edfb", foreground="#1e3a5f",
                        bordercolor="#c6d8f2", focusthickness=0,
                        padding=(12, 5), relief="flat",
                        font=("Microsoft YaHei UI", 10, "bold"))
        style.map("Menu.TMenubutton",
                  background=[("active", "#d3e4fb")],
                  foreground=[("active", "#16305c")])

        # 勾选 / 单选
        style.configure("TCheckbutton", background=self.C_CARD, foreground=self.C_FG,
                        indicatorcolor="#ffffff", indicatorbackground="#ffffff",
                        bordercolor="#c6d2e1", focuscolor=self.C_CARD)
        style.map("TCheckbutton",
                  indicatorcolor=[("selected", self.C_ACCENT), ("active", "#e7f0fd")],
                  foreground=[("active", "#1e3a5f")])
        style.configure("TRadiobutton", background=self.C_CARD, foreground=self.C_FG,
                        indicatorcolor="#ffffff", focuscolor=self.C_CARD)
        style.map("TRadiobutton", indicatorcolor=[("selected", self.C_ACCENT)])

        # 滚动条
        style.configure("Vertical.TScrollbar", background="#cdd8e6",
                        troughcolor=self.C_BG, bordercolor=self.C_BG,
                        arrowcolor=self.C_MUTED, gripcount=0)
        style.map("Vertical.TScrollbar", background=[("active", "#b3c4da")])
        style.configure("Horizontal.TScrollbar", background="#cdd8e6",
                        troughcolor=self.C_BG, bordercolor=self.C_BG,
                        arrowcolor=self.C_MUTED, gripcount=0)
        style.map("Horizontal.TScrollbar", background=[("active", "#b3c4da")])

        # 表格（文件管理器）
        style.configure("Treeview", background=self.C_INPUT, fieldbackground=self.C_INPUT,
                        foreground=self.C_FG, bordercolor=self.C_BORDER, rowheight=26)
        style.configure("Treeview.Heading", background="#eef3f9", foreground="#1e3a5f",
                        relief="flat", padding=5, font=("Microsoft YaHei UI", 9, "bold"))
        style.map("Treeview",
                  background=[("selected", "#dbeafe")],
                  foreground=[("selected", "#1e3a8a")])
        style.map("Treeview.Heading", background=[("active", "#e2ebf7")])

        # 标签文字层级
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 14, "bold"),
                        foreground="#1e3a5f", background=self.C_CARD)
        style.configure("Sub.TLabel", font=("Microsoft YaHei UI", 9),
                        foreground=self.C_MUTED, background=self.C_CARD)
        style.configure("Status.TLabel", font=("Microsoft YaHei UI", 8),
                        foreground=self.C_MUTED, background=self.C_BAR)

        # 右键 / 下拉菜单
        self.option_add("*Menu.background", "#ffffff")
        self.option_add("*Menu.foreground", self.C_FG)
        self.option_add("*Menu.activeBackground", "#e3edfd")
        self.option_add("*Menu.activeForeground", "#1e3a8a")
        self.option_add("*Menu.borderWidth", 0)
        self.option_add("*Menu.relief", "flat")

    def _dark_titlebar(self, widget=None):
        """Windows 10/11 深色标题栏；不支持时静默忽略。"""
        try:
            import ctypes
            w = widget or self
            hwnd = w.winfo_id()
            val = ctypes.c_int(1)
            for attr in (20, 19):
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(val), ctypes.sizeof(val))
        except Exception:
            pass

    def _build_ui(self):
        # 顶部标题栏（深蓝 + 青色科技分隔线）
        header = tk.Frame(self, bg=self.C_HEADER, height=54)
        header.pack(fill="x")
        header.pack_propagate(False)
        self.header = header
        self._logo_img = self._load_caishen(40)
        if self._logo_img:
            tk.Label(header, image=self._logo_img, bg=self.C_HEADER).pack(
                side="left", padx=(14, 8), pady=7)
        tk.Label(header, text=APP_NAME, bg=self.C_HEADER, fg="#1e3a5f",
                 font=("Microsoft YaHei UI", 15, "bold")).pack(side="left", padx=(0, 16))
        tk.Frame(self, height=1, bg="#cdd9e8").pack(fill="x")

        # 菜单：用深色 Menubutton 放在标题栏，避免 Windows 原生菜单栏白条
        m_set = tk.Menu(self, tearoff=0, bg="#ffffff", fg=self.C_FG,
                        activebackground=self.C_ACCENT, activeforeground="#ffffff",
                        borderwidth=0)
        m_set.add_command(label="运行设置（日志 / 导出）…", command=self.open_settings)
        m_set.add_command(label="导出当前运行日志…", command=self.export_log)
        m_set.add_separator()
        m_set.add_command(label="打开截图目录", command=self.open_shot_dir)
        m_set.add_command(label="打开日志目录", command=self.open_log_dir)
        m_help = tk.Menu(self, tearoff=0, bg="#ffffff", fg=self.C_FG,
                         activebackground=self.C_ACCENT, activeforeground="#ffffff",
                         borderwidth=0)
        m_help.add_command(label="使用说明", command=self.show_help)
        m_help.add_command(label="关于", command=self.show_about)

        menu_box = tk.Frame(header, bg=self.C_HEADER)
        menu_box.pack(side="left", padx=(6, 0))
        ttk.Menubutton(menu_box, text="设置 ▾", style="Menu.TMenubutton",
                       menu=m_set).pack(side="left")
        ttk.Menubutton(menu_box, text="帮助 ▾", style="Menu.TMenubutton",
                       menu=m_help).pack(side="left", padx=(8, 0))

        # 底部固定区（终端 + 状态栏）：不随上方功能区滚动，输入框始终可见
        bottom_wrap = ttk.Frame(self)
        bottom_wrap.pack(side="bottom", fill="x")
        self.bottom_wrap = bottom_wrap

        # 上方功能区可垂直 / 水平滚动
        top_wrap = ttk.Frame(self)
        top_wrap.pack(side="top", fill="both", expand=True)
        self.body_canvas = tk.Canvas(top_wrap, highlightthickness=0, borderwidth=0,
                                     bg=self.C_BG)
        body_scroll = ttk.Scrollbar(top_wrap, orient="vertical",
                                    command=self.body_canvas.yview)
        body_xscroll = ttk.Scrollbar(top_wrap, orient="horizontal",
                                     command=self.body_canvas.xview)
        self.body_scroll = body_scroll
        self.body_xscroll = body_xscroll
        self.body_canvas.configure(yscrollcommand=body_scroll.set,
                                   xscrollcommand=body_xscroll.set)
        body_scroll.pack(side="right", fill="y")
        body_xscroll.pack(side="bottom", fill="x")
        self.body_canvas.pack(side="left", fill="both", expand=True)
        body = ttk.Frame(self.body_canvas, padding=8)
        self.body = body
        self._body_win = self.body_canvas.create_window((0, 0), window=body, anchor="nw")

        # ① 设备连接
        dev_box = ttk.LabelFrame(body, text="① 设备连接（USB / 网络 ADB）", padding=8)
        dev_box.pack(fill="x")

        row1 = ttk.Frame(dev_box)
        row1.pack(fill="x")
        ttk.Button(row1, text="一键启动 ADB 并连接", style="Accent.TButton",
                   command=self.one_click_connect).pack(side="left")
        ttk.Button(row1, text="刷新设备", command=lambda: self.refresh_devices()).pack(side="left", padx=(6, 0))
        ttk.Button(row1, text="🔧 修复ADB", command=self.repair_adb).pack(side="left", padx=(6, 0))
        self.dev_combo = ttk.Combobox(row1, state="readonly", width=46)
        self.dev_combo.pack(side="left", padx=6)
        self.dev_combo.bind("<<ComboboxSelected>>", self.on_device_change)
        self.btn_shell = ttk.Button(row1, text="连接终端", command=self.toggle_shell)
        self.btn_shell.pack(side="left")
        self.auto_var = tk.BooleanVar(value=self.cfg.get("auto_refresh", True))
        ttk.Checkbutton(row1, text="自动刷新", variable=self.auto_var,
                        command=self._save_ui_cfg).pack(side="left", padx=8)

        row2 = ttk.Frame(dev_box)
        row2.pack(fill="x", pady=(6, 0))
        ttk.Label(row2, text="网络ADB IP（手动输入）：").pack(side="left")
        self.ip_var = tk.StringVar(value="")  # 不记忆 IP，避免连错主板
        self.ip_entry = ttk.Entry(row2, textvariable=self.ip_var, width=16)
        self.ip_entry.pack(side="left")
        ttk.Label(row2, text="端口").pack(side="left", padx=(6, 2))
        self.port_var = tk.StringVar(value="5555")
        ttk.Entry(row2, textvariable=self.port_var, width=6).pack(side="left")
        ttk.Button(row2, text="连接", command=self.net_connect).pack(side="left", padx=(6, 0))
        ttk.Button(row2, text="断开网络", command=self.net_disconnect).pack(side="left", padx=(6, 0))
        ttk.Button(row2, text="无线配对码", command=self.open_pair_window).pack(side="left", padx=(6, 0))

        row2b = ttk.Frame(dev_box)
        row2b.pack(fill="x", pady=(4, 0))
        ttk.Button(row2b, text="首次USB激活网络ADB", command=self.usb_to_tcp).pack(side="left")
        ttk.Button(row2b, text="打开USB调试设置", command=self.open_dev_settings).pack(side="left", padx=(6, 0))

        # ② 投屏
        cast_box = ttk.LabelFrame(body, text="② 投屏（scrcpy）", padding=8)
        cast_box.pack(fill="x", pady=(8, 0))

        c1 = ttk.Frame(cast_box)
        c1.pack(fill="x")
        self.v_stay = tk.BooleanVar(value=self.cfg.get("stay_awake", True))
        self.v_off = tk.BooleanVar(value=self.cfg.get("turn_screen_off", False))
        self.v_full = tk.BooleanVar(value=self.cfg.get("fullscreen", False))
        self.v_top = tk.BooleanVar(value=self.cfg.get("always_on_top", False))
        ttk.Checkbutton(c1, text="保持唤醒", variable=self.v_stay, command=self._save_ui_cfg).pack(side="left")
        ttk.Checkbutton(c1, text="投屏时关闭设备屏幕", variable=self.v_off, command=self._save_ui_cfg).pack(side="left", padx=8)
        ttk.Checkbutton(c1, text="全屏", variable=self.v_full, command=self._save_ui_cfg).pack(side="left")
        ttk.Checkbutton(c1, text="窗口置顶", variable=self.v_top, command=self._save_ui_cfg).pack(side="left", padx=8)

        ttk.Label(c1, text="最大分辨率").pack(side="left", padx=(12, 2))
        self.size_var = tk.StringVar(value=self.cfg.get("max_size", "原始"))
        ttk.Combobox(c1, textvariable=self.size_var, width=8, state="readonly",
                     values=["原始", "1920", "1280", "1024", "800"]).pack(side="left")
        ttk.Label(c1, text="码率Mbps").pack(side="left", padx=(8, 2))
        self.bitrate_var = tk.StringVar(value=str(self.cfg.get("bitrate", "8")))
        ttk.Entry(c1, textvariable=self.bitrate_var, width=5).pack(side="left")
        ttk.Label(c1, text="窗口标题").pack(side="left", padx=(8, 2))
        self.title_var = tk.StringVar(value=self.cfg.get("window_title", "ADB投屏"))
        ttk.Entry(c1, textvariable=self.title_var, width=16).pack(side="left")

        c2 = ttk.Frame(cast_box)
        c2.pack(fill="x", pady=(6, 0))
        ttk.Label(c2, text="额外参数：").pack(side="left")
        self.extra_var = tk.StringVar(value=self.cfg.get("extra_args", ""))
        ttk.Entry(c2, textvariable=self.extra_var).pack(side="left", fill="x", expand=True)
        self.btn_cast = ttk.Button(c2, text="▶ 一键投屏", style="Accent.TButton",
                                   command=self.toggle_scrcpy)
        self.btn_cast.pack(side="left", padx=(8, 0))

        # ③ 快捷操作
        quick_box = ttk.LabelFrame(body, text="③ 常用调试操作（命令在下方终端执行）", padding=8)
        quick_box.pack(fill="x", pady=(8, 0))
        buttons = [
            ("设备信息", "info"),
            ("网络信息", "netinfo"),
            ("实时日志 logcat", "logcat"),
            ("清空日志", "logcat_clear"),
            ("唤醒屏幕", "wake"),
            ("熄灭屏幕", "sleep"),
            ("保持常亮", "stayon"),
            ("取消常亮", "stayoff"),
            ("截图保存", "shot"),
            ("安装APK", "apk"),
            ("推送文件", "push"),
            ("拉取文件", "pull"),
            ("重启设备", "reboot"),
            ("重启到Recovery", "recovery"),
            ("🧰 调试工具箱", "toolbox"),
        ]
        # 快捷按钮按容器宽度自动换行列数（高 DPI / 窄屏下不会把后几列挤出可视区）
        self._quick_btns = []
        for text, key in buttons:
            b = ttk.Button(quick_box, text=text,
                           command=lambda k=key: self.quick_action(k))
            self._quick_btns.append(b)
        _quick_state = {"cols": 0}

        def _relayout_quick(_event=None):
            try:
                avail = quick_box.winfo_width() - 18
            except Exception:
                avail = 0
            if avail <= 0:
                return
            # 按最宽按钮估算列数；按钮保持自然宽度、左对齐，不拉伸留白
            try:
                btn_w = max(b.winfo_reqwidth() for b in self._quick_btns)
            except Exception:
                btn_w = 150
            step = btn_w + 10
            cols = max(2, min(7, int(avail // step)))
            if cols == _quick_state["cols"]:
                return
            _quick_state["cols"] = cols
            for c in range(7):
                quick_box.columnconfigure(c, weight=0)
            for i, b in enumerate(self._quick_btns):
                r, c = divmod(i, cols)
                b.grid(row=r, column=c, padx=4, pady=4, sticky="w")

        quick_box.bind("<Configure>",
                       lambda e: self.after(40, _relayout_quick))
        self._relayout_quick = _relayout_quick
        self.after(200, _relayout_quick)

        # ④ 终端
        # 用经典 LabelFrame：它支持 wm manage 弹出为独立窗口（ttk.LabelFrame 不支持）
        term_box = tk.LabelFrame(
            bottom_wrap, text="④ ADB Shell 终端（Enter 发送 · Shift+Enter 换行 · ↑↓ 历史 · Ctrl+C 中断）",
            padx=10, pady=8, bg=self.C_CARD, fg=self.C_CYAN,
            font=("Microsoft YaHei UI", 9, "bold"),
            relief="flat", bd=0, highlightthickness=1,
            highlightbackground=self.C_BORDER, highlightcolor=self.C_ACCENT)
        term_box.pack(side="top", fill="x", padx=8, pady=(8, 0))
        self.term_box = term_box
        self.term_detached = False
        self._term_pack_info = {"fill": "x", "padx": 8, "pady": (8, 0)}

        self.term = tk.Text(term_box, wrap="char", height=9,
                            bg="#eef2f7", fg="#334155", insertbackground=self.C_CYAN,
                            font=("Consolas", 10), relief="flat", padx=8, pady=6,
                            highlightthickness=1, highlightbackground=self.C_BORDER)
        self.term.pack(fill="x")
        self.term.tag_config("cmd", foreground="#1d4ed8", font=("Consolas", 10, "bold"))
        self.term.tag_config("ok", foreground="#15803d")
        self.term.tag_config("err", foreground="#dc2626")
        self.term.tag_config("warn", foreground="#b45309")
        self.term.tag_config("dim", foreground="#475569")
        self.term.configure(state="disabled")

        input_row = ttk.Frame(term_box)
        input_row.pack(fill="x", pady=(6, 0))
        top_line = ttk.Frame(input_row)
        top_line.pack(fill="x")
        ttk.Label(top_line, text=">", font=("Consolas", 10, "bold")).pack(
            side="left", anchor="n", pady=(3, 0))
        input_wrap = tk.Frame(top_line, bg=self.C_BORDER, bd=1)
        input_wrap.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self.cmd_entry = tk.Text(input_wrap, height=2, font=("Consolas", 10),
                                 wrap="none", relief="flat", borderwidth=0,
                                 highlightthickness=0, bg=self.C_INPUT,
                                 fg=self.C_FG, insertbackground=self.C_CYAN)
        self.cmd_entry.pack(fill="x")

        btn_line = ttk.Frame(input_row)
        btn_line.pack(fill="x", pady=(5, 0))
        ttk.Button(btn_line, text="发送(Enter)", command=self.send_command).pack(side="left")
        ttk.Button(btn_line, text="中断 Ctrl+C", command=self.send_interrupt).pack(side="left", padx=(6, 0))
        ttk.Button(btn_line, text="🔄 重连", command=self.reconnect_shell).pack(side="left", padx=(6, 0))
        ttk.Button(btn_line, text="清屏", command=self.clear_term).pack(side="left", padx=(6, 0))
        self.btn_detach = ttk.Button(btn_line, text="⤢ 独立窗口", command=self.detach_term)
        self.btn_detach.pack(side="right")

        # 状态栏（必须在 canvas/滚动条之前参与 pack 分配，否则会被挤到右侧竖条）
        self.status_var = tk.StringVar(value="就绪")
        bar = ttk.Frame(bottom_wrap, style="Bar.TFrame", relief="flat")
        bar.pack(side="bottom", fill="x")
        self.status_bar = bar
        ttk.Label(bar, textvariable=self.status_var, style="Status.TLabel",
                  padding=(8, 3)).pack(side="left")
        self.adb_status_var = tk.StringVar(value="ADB：未检测")
        ttk.Label(bar, textvariable=self.adb_status_var, style="Status.TLabel",
                  padding=(8, 3)).pack(side="right")

        # 宽窗口：内层铺满视口；窄窗口：按内容自然宽度，出现横向滚动而不裁切
        def _on_body_canvas_configure(event):
            self.body_canvas.itemconfig(self._body_win, width=event.width)
            body.update_idletasks()
            req_w = body.winfo_reqwidth()
            req_h = body.winfo_reqheight()
            self.body_canvas.itemconfig(
                self._body_win,
                width=max(event.width, req_w),
                height=max(event.height, req_h))
        self.body_canvas.bind("<Configure>", _on_body_canvas_configure)
        body.bind("<Configure>", lambda e: self.body_canvas.configure(
            scrollregion=self.body_canvas.bbox("all")))

        def _on_body_wheel(event):
            w = self.winfo_containing(event.x_root, event.y_root)
            if w is None:
                return
            try:
                if w.winfo_toplevel() is not self:
                    return
            except tk.TclError:
                return
            # 终端日志/输入框内部自行滚动，不联动外层画布
            node = w
            while node is not None:
                if node is self.term or node is self.cmd_entry:
                    return
                node = getattr(node, "master", None)
            self.body_canvas.yview_scroll(int(-event.delta / 120), "units")
        self.bind_all("<MouseWheel>", _on_body_wheel)

    def _bind_events(self):
        self.cmd_entry.bind("<Return>", self._on_input_return)
        self.cmd_entry.bind("<Up>", self.history_up)
        self.cmd_entry.bind("<Down>", self.history_down)
        self.cmd_entry.bind("<Control-c>", self.on_entry_copy_or_interrupt)
        # 显式接管粘贴（Ctrl+V / 右键菜单都走 _paste），阻止默认行为，避免重复插入
        self.cmd_entry.bind("<Control-v>", self._paste)
        self.cmd_entry.bind("<Control-V>", self._paste)
        # 终端右键菜单
        self.term_menu = tk.Menu(self, tearoff=0)
        self.term_menu.add_command(label="复制", command=self.term_copy)
        self.term_menu.add_command(label="全选", command=self.term_select_all)
        self.term.bind("<Button-3>", self._term_right_click)
        self.cmd_entry.bind("<Button-3>", self._entry_right_click)

    def _on_input_return(self, event):
        # Shift+Enter 换行；普通 Enter 发送
        if event.state & 0x0001:
            return None
        self.send_command()
        return "break"

    # ---------------- 配置 ----------------
    def _save_ui_cfg(self):
        self.cfg.update({
            "stay_awake": self.v_stay.get(),
            "turn_screen_off": self.v_off.get(),
            "fullscreen": self.v_full.get(),
            "always_on_top": self.v_top.get(),
            "max_size": self.size_var.get(),
            "bitrate": self.bitrate_var.get(),
            "window_title": self.title_var.get(),
            "extra_args": self.extra_var.get(),
            "auto_refresh": self.auto_var.get(),
        })
        save_config(self.cfg)

    def open_settings(self):
        win = tk.Toplevel(self)
        win.configure(bg="#dde5ee")
        win.title("运行设置")
        win.geometry("580x340")
        win.resizable(False, False)
        win.transient(self)
        win.grab_set()

        ttk.Label(win, text="ADB 与投屏组件已内置，无需单独安装或指定路径。",
                  font=("Microsoft YaHei UI", 10, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", padx=18, pady=(18, 8))

        adb_ok = bool(self.adb_path) and os.path.isfile(self.adb_path)
        scr_ok = bool(self.scrcpy_path) and os.path.isfile(self.scrcpy_path)
        ttk.Label(win, text="ADB 调试组件：%s" % ("已内置 ✓" if adb_ok else "缺失（安装包可能不完整）"),
                  foreground="#15803d" if adb_ok else "#dc2626").grid(
            row=1, column=0, columnspan=3, sticky="w", padx=24, pady=2)
        ttk.Label(win, text="投屏组件 scrcpy：%s" % ("已内置 ✓" if scr_ok else "缺失（安装包可能不完整）"),
                  foreground="#15803d" if scr_ok else "#dc2626").grid(
            row=2, column=0, columnspan=3, sticky="w", padx=24, pady=2)

        log_var = tk.BooleanVar(value=bool(self.cfg.get("enable_log_file")))

        def on_toggle_log():
            self.cfg["enable_log_file"] = bool(log_var.get())
            save_config(self.cfg)
            if self.cfg["enable_log_file"]:
                self._open_op_log()
                if self._op_log_path:
                    self.log("已开启运行日志，文件：%s" % self._op_log_path, "ok")
            else:
                self._close_op_log()
                self.log("已关闭运行日志，不再写入文件。", "dim")

        ttk.Checkbutton(
            win,
            text="启用运行日志（默认关闭；排查问题时勾选，将记录到 logs 目录）",
            variable=log_var, command=on_toggle_log).grid(
            row=3, column=0, columnspan=3, sticky="w", padx=16, pady=(16, 4))
        ttk.Label(win,
                  text="日志默认不生成。需要反馈问题时，可勾选后复现操作，或直接点下方“导出当前日志”。",
                  foreground="#64748b").grid(row=4, column=0, columnspan=3, sticky="w", padx=24)

        btns = tk.Frame(win, bg="#dde5ee")
        btns.grid(row=5, column=0, columnspan=3, sticky="e", padx=16, pady=20)
        ttk.Button(btns, text="导出当前日志…", command=self.export_log).pack(side="left", padx=6)
        ttk.Button(btns, text="打开日志目录", command=self.open_log_dir).pack(side="left", padx=6)
        ttk.Button(btns, text="完成", command=win.destroy).pack(side="left", padx=6)

        win.update_idletasks()
        w, h = win.winfo_width(), win.winfo_height()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        win.geometry("%dx%d+%d+%d" % (w, h, (sw - w) // 2, (sh - h) // 2))

    def export_log(self):
        """把终端当前全部内容另存为 md/txt，供客户反馈问题。"""
        try:
            content = self.term.get("1.0", "end-1c")
        except Exception:
            content = ""
        if not content.strip():
            messagebox.showinfo("导出日志", "当前没有可导出的日志内容。")
            return
        path = filedialog.asksaveasfilename(
            title="导出运行日志",
            defaultextension=".md",
            initialfile="运行日志_%s.md" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"),
            filetypes=[("Markdown/文本", "*.md *.txt"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            self.log("日志已导出：%s" % path, "ok")
            messagebox.showinfo("导出成功", "日志已保存到：\n%s" % path)
        except Exception as e:
            messagebox.showerror("导出失败", str(e))

    def open_log_dir(self):
        if not os.path.isdir(LOG_DIR):
            messagebox.showinfo(
                "日志目录",
                "当前未开启文件日志，logs 目录尚未生成。\n"
                "需要记录时，请在「设置 → 运行设置」中勾选“启用运行日志”。")
            return
        try:
            os.startfile(LOG_DIR)
        except Exception as e:
            messagebox.showerror("打开失败", str(e))

    def open_shot_dir(self):
        d = self.cfg.get("screenshot_dir") or SHOT_DIR_DEFAULT
        os.makedirs(d, exist_ok=True)
        os.startfile(d)

    def show_help(self):
        messagebox.showinfo(
            "使用说明",
            "1. 安卓主板：设置 → 关于本机 → 连续点击“版本号”7次开启开发者选项；\n"
            "   进入开发者选项，打开“USB 调试”，用数据线连接电脑，主板弹窗点“允许”。\n"
            "2. 点【一键启动 ADB 并连接】，设备出现在下拉框即连接成功。\n"
            "3. 点【一键投屏】即可显示主板画面；勾选“投屏时关闭设备屏幕”可省电。\n"
            "4. 下方终端可直接输入 shell 命令（如 ls、getprop、logcat），\n"
            "   ↑↓ 翻历史，Ctrl+C 中断当前命令（如 logcat）。\n"
            "   投屏与终端可同时使用；若投屏后键盘输入进了投屏画面，\n"
            "   用鼠标点一下终端输入框即可。终端若因 adb 重启短暂断开会自动重连。\n"
            "5. 网络 ADB（免 USB 线）：主板先连 WiFi 或插网线，USB 连着时点\n"
            "   【首次USB激活网络ADB】，成功后即可拔线；以后直接输入 IP 点【连接】。\n"
            "   普通 IP 连接不需要配对码。若主板“无线调试”里有“使用配对码配对设备”，\n"
            "   点【无线配对码】，填入弹窗中的配对 IP/端口和 6 位码，配对成功后自动连接。\n"
            "   注意：重启主板后网络监听可能失效，需重新插 USB 激活一次。\n"
            "6. 截图、装 APK、文件推送/拉取均在“常用调试操作”区。\n"
            "7. 本软件内置 adb、scrcpy 等开源组件（Apache-2.0 许可），"
            "完整许可与来源见【帮助 → 关于 → 开源许可】。\n\n"
            "注意：若设备显示 unauthorized，请在主板屏幕上勾选“一律允许”并确定。",
        )

    def show_about(self):
        win = tk.Toplevel(self)
        win.title("关于")
        win.configure(bg=self.C_CARD)
        win.resizable(False, False)
        win.transient(self)
        img = self._load_caishen(104)
        if img:
            self._about_img = img
            tk.Label(win, image=img, bg=self.C_CARD).pack(pady=(20, 10))
        tk.Label(win, text=APP_NAME, bg=self.C_CARD, fg=self.C_CYAN,
                 font=("Microsoft YaHei UI", 14, "bold")).pack()
        tk.Label(win, text="v1.8.2", bg=self.C_CARD, fg=self.C_MUTED).pack(pady=(2, 10))
        tk.Label(win,
                 text="内置 adb（Google）、scrcpy（Genymobile），并使用 OpenCV/NumPy/Pillow 解码网络视频流；均为开源组件。",
                 bg=self.C_CARD, fg=self.C_FG, wraplength=420, justify="center").pack(pady=(0, 2))
        tk.Label(win, text="本工具仅用于设备调试。",
                 bg=self.C_CARD, fg=self.C_MUTED).pack(pady=(0, 14))
        btn_row = tk.Frame(win, bg=self.C_CARD)
        btn_row.pack(pady=(0, 16))
        ttk.Button(btn_row, text="开源许可", command=self.show_licenses).pack(side="left", padx=8)
        ttk.Button(btn_row, text="确定", command=win.destroy).pack(side="left", padx=8)
        win.update_idletasks()
        w, h = win.winfo_width(), win.winfo_height()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        win.geometry("%dx%d+%d+%d" % (w, h, (sw - w) // 2, (sh - h) // 2))

    def _load_license_text(self):
        path = resource_path(os.path.join("tools", "开源组件许可说明.txt"))
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        except Exception:
            return (
                "本软件内置 adb（Google，Apache-2.0）、scrcpy（Genymobile，Apache-2.0），"
                "并使用 OpenCV（Apache-2.0）、NumPy（BSD-3-Clause）、Pillow（HPND/MIT 类）。\n"
                "完整许可说明见 tools/开源组件许可说明.txt，或访问：\n"
                "https://www.apache.org/licenses/LICENSE-2.0\n"
            )

    def show_licenses(self):
        win = tk.Toplevel(self)
        win.title("开源组件与许可")
        win.configure(bg=self.C_CARD)
        win.transient(self)
        win.grab_set()
        win.geometry("700x560")

        top = tk.Frame(win, bg=self.C_CARD)
        top.pack(fill="x", padx=14, pady=(12, 6))
        tk.Label(top, text="开源组件与许可说明", bg=self.C_CARD, fg=self.C_CYAN,
                 font=("Microsoft YaHei UI", 12, "bold")).pack(side="left")

        body = tk.Frame(win, bg=self.C_CARD)
        body.pack(fill="both", expand=True, padx=14)
        txt = tk.Text(body, wrap="word", bg="#ffffff", fg="#1f2937",
                      font=("Microsoft YaHei UI", 9), relief="flat",
                      padx=12, pady=10, spacing1=2)
        sb = ttk.Scrollbar(body, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        txt.insert("1.0", self._load_license_text())
        txt.configure(state="disabled")

        bar = tk.Frame(win, bg=self.C_CARD)
        bar.pack(fill="x", padx=14, pady=12)

        def open_tool_file(rel):
            p = resource_path(rel)
            if os.path.isfile(p):
                try:
                    os.startfile(p)
                except Exception as e:
                    messagebox.showerror("打开失败", str(e), parent=win)
            else:
                messagebox.showinfo("提示", "未找到许可文件：\n%s" % p, parent=win)

        def copy_all():
            self.clipboard_clear()
            self.clipboard_append(self._load_license_text())
            messagebox.showinfo("已复制", "许可说明已复制到剪贴板。", parent=win)

        ttk.Button(bar, text="scrcpy 许可证",
                   command=lambda: open_tool_file(os.path.join("tools", "scrcpy", "LICENSE.txt"))
                   ).pack(side="left", padx=4)
        ttk.Button(bar, text="adb 许可声明",
                   command=lambda: open_tool_file(os.path.join("tools", "platform-tools", "NOTICE.txt"))
                   ).pack(side="left", padx=4)
        ttk.Button(bar, text="Apache-2.0 全文(网页)",
                   command=lambda: webbrowser.open("https://www.apache.org/licenses/LICENSE-2.0")
                   ).pack(side="left", padx=4)
        ttk.Button(bar, text="复制全部", command=copy_all).pack(side="right", padx=4)
        ttk.Button(bar, text="关闭", command=win.destroy).pack(side="right", padx=4)

        win.update_idletasks()
        w, h = win.winfo_width(), win.winfo_height()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        win.geometry("%dx%d+%d+%d" % (w, h, (sw - w) // 2, (sh - h) // 2))

    # ---------------- 终端输出 ----------------
    def log(self, text, tag="dim"):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        line = "[%s] %s\n" % (ts, text)
        self._append_text(line, tag)
        self._write_op_log(line)

    def _write_op_log(self, line):
        """开启文件日志时，把操作记录同步追加到 logs 目录。"""
        fp = getattr(self, "op_log_fp", None)
        if not fp:
            return
        try:
            fp.write(line)
            fp.flush()
        except Exception:
            pass

    def _open_op_log(self):
        self._close_op_log()
        if not self.cfg.get("enable_log_file"):
            return
        d = ensure_log_dir()
        if not d:
            return
        path = os.path.join(
            d, "运行日志_%s.log" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        try:
            self.op_log_fp = open(path, "a", encoding="utf-8")
            self._op_log_path = path
        except Exception:
            self.op_log_fp = None
            self._op_log_path = ""

    def _close_op_log(self):
        if self.op_log_fp:
            try:
                self.op_log_fp.close()
            except Exception:
                pass
        self.op_log_fp = None

    def _append_text(self, text, tag=None):
        self.term.configure(state="normal")
        if tag:
            self.term.insert("end", text, tag)
        else:
            self.term.insert("end", text)
        self.term.configure(state="disabled")
        # 始终跟随最新输出滚动到底部
        self.term.see("end")

    # 主板返回内容中常见的错误关键词（命中整行标红）
    _ERR_RE = re.compile(
        r"(error|failed|failure|denied|permission denied|not found|"
        r"no such file|cannot|unable|invalid|refused|exception|fatal|"
        r"timed out|command not found|错误|失败|拒绝|不存在|无法|权限|超时)",
        re.I)

    def _append_shell_output(self, data):
        """写入主板返回；对错误行整行标红，普通返回保持浅灰，与蓝色命令区分。"""
        if not data:
            return
        self.term.configure(state="normal")
        try:
            start_line = int(self.term.index("end-1c").split(".")[0])
        except tk.TclError:
            start_line = 1
        self.term.insert("end", data)
        try:
            end_line = int(self.term.index("end-1c").split(".")[0])
        except tk.TclError:
            end_line = start_line
        for ln in range(start_line, end_line + 1):
            try:
                line = self.term.get("%d.0" % ln, "%d.end" % ln)
            except tk.TclError:
                continue
            if self._ERR_RE.search(line):
                self.term.tag_add("err", "%d.0" % ln, "%d.end+1c" % ln)
        self.term.configure(state="disabled")
        self.term.see("end")

    def clear_term(self):
        self.term.configure(state="normal")
        self.term.delete("1.0", "end")
        self.term.configure(state="disabled")

    def detach_term(self):
        """把终端区弹出为独立大窗口；再次点击或关闭窗口则收回主界面。"""
        if self.term_detached:
            self.attach_term()
            return
        # 必须先解除 pack 布局，再 wm manage，否则窗口可能不显示或尺寸异常
        self.term_box.pack_forget()
        self.term_detached = True
        try:
            self.tk.call("wm", "manage", self.term_box)
        except tk.TclError:
            self.term_detached = False
            self.term_box.pack(**self._term_pack_info)
            messagebox.showerror("提示", "当前系统不支持把终端弹出为独立窗口。")
            return
        # 独立窗口中让日志区占满剩余空间，输入框/按钮固定在底部
        self.term.pack_configure(fill="both", expand=True)
        self.update_idletasks()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = min(1040, max(720, int(sw * 0.72)))
        h = min(760, max(520, int(sh * 0.78)))
        x, y = max(0, (sw - w) // 2), max(0, (sh - h) // 2 - 20)
        self.tk.call("wm", "geometry", self.term_box, "%dx%d+%d+%d" % (w, h, x, y))
        self.tk.call("wm", "title", self.term_box, "ADB Shell 终端（独立窗口）")
        self.tk.call("wm", "protocol", self.term_box,
                     "WM_DELETE_WINDOW", self.attach_term)
        # 强制显示、置顶并抢焦点，避免弹出后“整个窗口消失”
        self.tk.call("wm", "deiconify", self.term_box)
        self.tk.call("wm", "state", self.term_box, "normal")
        self.term_box.lift()
        self.btn_detach.configure(text="⤓ 收回主界面")
        self.term.focus_set()
        self.after(60, lambda: self._dark_titlebar(self.term_box))

    def attach_term(self):
        if not self.term_detached:
            return
        self.term_detached = False
        try:
            self.tk.call("wm", "forget", self.term_box)
        except tk.TclError:
            pass
        self.update_idletasks()
        self.term_box.pack(**self._term_pack_info)
        # 收回主界面后日志区恢复固定高度，避免挤占上方功能区
        self.term.pack_configure(fill="x", expand=False)
        self.update_idletasks()
        self.btn_detach.configure(text="⤢ 独立窗口")
        self.term.focus_set()

    def term_copy(self):
        try:
            sel = self.term.get("sel.first", "sel.last")
            self.clipboard_clear()
            self.clipboard_append(sel)
        except tk.TclError:
            pass

    def term_select_all(self):
        self.term.tag_add("sel", "1.0", "end-1c")

    def _term_right_click(self, event):
        self.term_menu.tk_popup(event.x_root, event.y_root)

    def _entry_right_click(self, event):
        m = tk.Menu(self, tearoff=0)
        m.add_command(label="粘贴", command=self._paste)
        m.add_command(label="全选",
                      command=lambda: self.cmd_entry.tag_add("sel", "1.0", "end-1c"))
        m.tk_popup(event.x_root, event.y_root)

    def _paste(self, event=None):
        """统一粘贴：CRLF 归一、去掉首尾多余换行、替换选中内容。
        返回 break 阻止 Text 默认粘贴，保证只插入一次。"""
        try:
            text = self.cmd_entry.clipboard_get()
        except tk.TclError:
            return "break"
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = text.strip("\n")
        try:
            self.cmd_entry.delete("sel.first", "sel.last")
        except tk.TclError:
            pass
        self.cmd_entry.insert("insert", text)
        self.cmd_entry.see("insert")
        return "break"

    def on_entry_copy_or_interrupt(self, event):
        # 输入框有选中文字时执行复制，否则发送 Ctrl+C 中断
        try:
            if self.cmd_entry.tag_ranges("sel"):
                self.clipboard_clear()
                self.clipboard_append(
                    self.cmd_entry.get("sel.first", "sel.last"))
                return "break"
        except tk.TclError:
            pass
        self.send_interrupt()
        return "break"

    # ---------------- 设备管理 ----------------
    def _update_adb_status(self):
        if self.adb_path:
            meipass = getattr(sys, "_MEIPASS", None)
            if meipass and os.path.normcase(self.adb_path).startswith(os.path.normcase(meipass)):
                self.adb_status_var.set("ADB：已内置")
            else:
                self.adb_status_var.set("ADB：%s" % self.adb_path)
        else:
            self.adb_status_var.set("ADB：未找到（安装包可能不完整）")

    def current_serial(self):
        txt = self.dev_combo.get()
        return self.serial_map.get(txt, "")

    def one_click_connect(self):
        if not self.adb_path:
            messagebox.showerror("缺少 ADB", "未找到内置 adb.exe，安装包可能不完整，请重新获取完整版本。")
            return
        self.status_var.set("正在启动 ADB 服务…")
        self.log("正在启动 ADB 服务…")
        threading.Thread(target=self._one_click_worker, daemon=True).start()

    def _one_click_worker(self):
        rc, out, err = run_cmd([self.adb_path, "start-server"], timeout=20)
        if rc != 0:
            self.q.put(("log", "adb start-server 失败：%s" % (err or out), "err"))
        self.refresh_devices()

    def repair_adb(self):
        """一键修复：重启 adb 服务、清理残留 adb 进程与 5037 端口占用。"""
        if not self.adb_path:
            messagebox.showerror("缺少 ADB", "未找到内置 adb.exe，安装包可能不完整。")
            return
        self.status_var.set("正在修复 ADB 服务…")
        self.log("开始修复 ADB：重启服务并清理残留进程/端口占用…")
        threading.Thread(target=self._repair_worker, daemon=True).start()

    def _port_owner_pid(self, port=5037):
        """返回监听指定端口的进程 PID（netstat），无则 None。"""
        try:
            rc, out, _ = run_cmd(["netstat", "-ano", "-p", "tcp"], timeout=8)
            if rc != 0:
                return None
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 5 and parts[0].upper() == "TCP" and \
                        parts[3].upper() == "LISTENING" and \
                        parts[1].endswith(":%d" % port):
                    try:
                        return int(parts[-1])
                    except ValueError:
                        return None
        except Exception:
            return None
        return None

    def _proc_name(self, pid):
        try:
            rc, out, _ = run_cmd(
                ["tasklist", "/fi", "PID eq %d" % pid, "/fo", "csv", "/nh"],
                timeout=8)
            if rc == 0 and out.strip():
                return out.strip().split('","')[0].strip('"')
        except Exception:
            pass
        return ""

    def _repair_worker(self):
        # 1) 先正常关闭 adb 服务（会通知占用 5037 的 server 退出）
        run_cmd([self.adb_path, "kill-server"], timeout=15)
        time.sleep(1.2)
        # 2) 若 5037 仍被占用：adb.exe 残留则强制结束；其他软件只提示不擅杀
        pid = self._port_owner_pid(5037)
        if pid:
            name = self._proc_name(pid)
            if name.lower() == "adb.exe":
                run_cmd(["taskkill", "/F", "/PID", str(pid)], timeout=10)
                self.q.put(("log", "已结束残留 adb 进程（PID=%s）。" % pid, "warn"))
                time.sleep(0.8)
            else:
                self.q.put(("log",
                            "5037 端口被 %s（PID=%s）占用。请退出该软件（如手机助手/模拟器/360）后再点一次“修复ADB”。"
                            % (name or "未知程序", pid), "err"))
        # 3) 重新启动服务并刷新设备
        rc, out, err = run_cmd([self.adb_path, "start-server"], timeout=20)
        if rc != 0:
            self.q.put(("log", "adb start-server 失败：%s" % (err or out), "err"))
        else:
            self.q.put(("log", "ADB 服务已重启，正在刷新设备列表…", "ok"))
        self.refresh_devices()

    def refresh_devices(self, auto=False):
        if not self.adb_path or self.refreshing:
            return
        self.refreshing = True
        threading.Thread(target=self._refresh_worker, args=(auto,), daemon=True).start()

    def _refresh_worker(self, auto):
        rc, out, err = run_cmd([self.adb_path, "devices", "-l"], timeout=15)
        devs = []
        if rc == 0:
            for line in out.splitlines()[1:]:
                line = line.strip()
                if not line or line.startswith("*"):
                    continue
                parts = line.split()
                if len(parts) >= 2:
                    serial, state = parts[0], parts[1]
                    model = ""
                    for p in parts[2:]:
                        if p.startswith("model:"):
                            model = p.split(":", 1)[1]
                    devs.append({"serial": serial, "state": state, "model": model or serial})
        else:
            self.q.put(("log", "读取设备列表失败：%s" % err, "err"))
        self.q.put(("devices", devs))
        self.refreshing = False

    def update_devices(self, devs):
        self.devices = devs
        self.serial_map = {}
        labels = []
        prev = self.current_serial()
        selected = ""
        for d in devs:
            label = "%s  [%s]  %s" % (d["model"], d["state"], d["serial"])
            labels.append(label)
            self.serial_map[label] = d["serial"]
            if d["serial"] == prev:
                selected = label
        self.dev_combo["values"] = labels
        if selected:
            self.dev_combo.set(selected)
        elif labels:
            # 优先选择 device 状态
            pref = next((l for l in labels if "[device]" in l), labels[0])
            self.dev_combo.set(pref)
            selected = pref
        else:
            self.dev_combo.set("")

        n_ok = sum(1 for d in devs if d["state"] == "device")
        if devs:
            self.status_var.set("发现 %d 台设备，%d 台可用" % (len(devs), n_ok))
            for d in devs:
                if d["state"] == "unauthorized":
                    self.log("设备 %s 未授权：请在主板屏幕勾选“一律允许使用这台计算机进行调试”。"
                             % d["serial"], "warn")
                elif d["state"] == "offline":
                    self.log("设备 %s 处于 offline 状态，可尝试重新插拔 USB 或执行 adb kill-server。"
                             % d["serial"], "warn")
            if n_ok:
                if not self.shell_wanted and not self.shell:
                    # 首次发现可用设备，自动连接终端
                    self.shell_wanted = True
                    self.connect_shell()
                elif self.shell_wanted and not self.shell and self.shell_reconnect_timer is None:
                    # 设备恢复在线，但重连定时器未运行（如 USB 重插、网络恢复）
                    self._schedule_reconnect()
        else:
            self.status_var.set("未发现设备")

    def on_device_change(self, event=None):
        # 用户手动切换设备：若终端处于保持连接状态，则重连到新设备
        if self.shell_wanted:
            self.connect_shell()

    def net_connect(self):
        ip = self.ip_var.get().strip()
        port = self.port_var.get().strip() or "5555"
        if not ip:
            messagebox.showwarning("提示", "请输入设备 IP 地址，例如 192.168.1.100")
            return
        if ":" not in ip:
            ip = "%s:%s" % (ip, port)
        # IP 仅本次使用，不写入配置，避免换主板后误连
        self.log("正在连接网络设备 %s …" % ip)
        threading.Thread(target=self._net_connect_worker, args=(ip,), daemon=True).start()

    def _net_connect_worker(self, ip):
        rc, out, err = run_cmd([self.adb_path, "connect", ip], timeout=15)
        msg = (out or err).strip()
        self.q.put(("log", "adb connect %s -> %s" % (ip, msg),
                    "ok" if rc == 0 and "connected" in msg.lower() else "warn"))
        self.refresh_devices()

    def net_disconnect(self):
        ip = self.ip_var.get().strip()
        if not ip:
            return
        if ":" not in ip:
            ip = "%s:%s" % (ip, self.port_var.get().strip() or "5555")
        threading.Thread(target=lambda: (
            run_cmd([self.adb_path, "disconnect", ip], timeout=10),
            self.refresh_devices()), daemon=True).start()
        self.log("已断开 %s" % ip)

    def usb_to_tcp(self):
        serial = self.current_serial()
        if not serial:
            messagebox.showwarning("提示", "请先通过 USB 连接并选择设备。")
            return
        self.log("正在将 %s 切换到网络 ADB（端口 5555）…" % serial)
        threading.Thread(target=self._usb_tcp_worker, args=(serial,), daemon=True).start()

    def _usb_tcp_worker(self, serial):
        import re
        # 1) 先确认主板已有可用 IP（WiFi/网线），没有则不做无意义的 tcpip 切换
        ip = ""
        iface_used = ""
        for iface in ("wlan0", "eth0"):
            rc, out, err = run_cmd(
                [self.adb_path, "-s", serial, "shell",
                 "ip -f inet addr show %s" % iface], timeout=10)
            m = re.search(r"inet\s+(\d+\.\d+\.\d+\.\d+)", out or "")
            if m and not m.group(1).startswith("127."):
                ip, iface_used = m.group(1), iface
                break
        if not ip:
            self.q.put(("log",
                        "主板当前没有可用网络 IP（WiFi 未连接、网口未插线）。"
                        "请先让主板联网（连 WiFi 或插网线），再点“USB 一键转网络”。",
                        "err"))
            return

        # 2) 切换到 tcpip 模式（部分设备会断开 USB 调试，属正常现象）
        rc, out, err = run_cmd([self.adb_path, "-s", serial, "tcpip", "5555"], timeout=15)
        if rc != 0:
            self.q.put(("log", "tcpip 切换失败：%s" % (err or out), "err"))
            return
        self.q.put(("log", "已开启网络 ADB 监听（5555），等待设备网络就绪…", "dim"))
        time.sleep(2.0)

        # 3) 重新取一次 IP（切换后网卡可能刷新）
        for iface in ("wlan0", "eth0"):
            rc, out, err = run_cmd(
                [self.adb_path, "-s", serial, "shell",
                 "ip -f inet addr show %s" % iface], timeout=10)
            m = re.search(r"inet\s+(\d+\.\d+\.\d+\.\d+)", out or "")
            if m and not m.group(1).startswith("127."):
                ip, iface_used = m.group(1), iface
                break

        self.q.put(("set_ip", ip))
        rc, out, err = run_cmd([self.adb_path, "connect", "%s:5555" % ip], timeout=15)
        msg = (out or err or "").strip()
        if rc == 0 and "connected" in msg.lower():
            self.q.put(("log",
                        "网络 ADB 已连接：%s（%s）。确认投屏/终端正常后即可拔掉 USB 线。"
                        % (ip, iface_used), "ok"))
        else:
            self.q.put(("log",
                        "连接 %s:5555 失败：%s。请检查：①电脑与主板是否同一网段；"
                        "②Windows 防火墙是否放行 adb；③主板是否开启网络调试。"
                        % (ip, msg), "err"))
        self.refresh_devices()

    def open_dev_settings(self):
        serial = self.current_serial()
        if not serial:
            messagebox.showwarning("提示", "请先连接设备。")
            return
        threading.Thread(target=lambda: run_cmd(
            [self.adb_path, "-s", serial, "shell", "am", "start", "-a",
             "android.settings.APPLICATION_DEVELOPMENT_SETTINGS"], timeout=10),
            daemon=True).start()
        self.log("已在主板上打开“开发者选项”设置页。")

    def open_pair_window(self):
        ip = self.ip_var.get().strip()
        if not ip:
            ser = self.current_serial() or ""
            m = re.match(r"(\d+\.\d+\.\d+\.\d+)", ser)
            if m:
                ip = m.group(1)
        win = getattr(self, "_pair_win", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    win.lift()
                    win.focus_force()
                    return
            except tk.TclError:
                pass
        self._pair_win = PairWindow(self, self.adb_path, ip)

    def open_app_manager(self):
        serial = self.current_serial()
        if not serial:
            messagebox.showwarning("提示", "请先连接并选择设备。")
            return
        win = getattr(self, "_appmgr_win", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    if getattr(win, "serial", None) == serial:
                        win.lift()
                        win.focus_force()
                        return
                    win.destroy()
            except tk.TclError:
                pass
        self._appmgr_win = AppManagerWindow(self, self.adb_path, serial)

    # ---------------- Shell 终端 ----------------
    def toggle_shell(self):
        if self.shell and self.shell.alive:
            # 用户主动断开：取消自动重连
            self.shell_wanted = False
            self._cancel_reconnect()
            self.close_shell()
            self.btn_shell.configure(text="连接终端")
            self.log("终端已断开（不会自动重连）。", "dim")
        else:
            self.shell_wanted = True
            self.connect_shell()

    def reconnect_shell(self):
        """Ctrl+C 退出、断线或手动重连：先清理旧会话再立即连接。"""
        serial = self.current_serial()
        if not serial:
            self.log("没有可用设备，无法重连终端（请先连接设备）。", "warn")
            return
        self.shell_wanted = True
        self._cancel_reconnect()
        self.close_shell()
        self.connect_shell()

    def connect_shell(self, auto=False):
        serial = self.current_serial()
        if not serial:
            if not auto:
                self.log("没有可用设备，无法连接终端。", "warn")
            return
        self._cancel_reconnect()
        self.close_shell()
        self.shell = ShellSession(self.adb_path, serial, self.q)
        self.btn_shell.configure(text="断开终端")
        self.shell_retry = 0
        if auto:
            self.log("终端已自动恢复连接：%s" % serial, "ok")
        else:
            self.log("ADB Shell 已连接：%s（输入 help 查看可用命令）" % serial, "ok")
        self.cmd_entry.focus_set()

    def close_shell(self):
        if self.shell:
            self.shell.close()
            self.shell = None
        self.btn_shell.configure(text="连接终端")

    def _cancel_reconnect(self):
        if self.shell_reconnect_timer is not None:
            try:
                self.after_cancel(self.shell_reconnect_timer)
            except Exception:
                pass
            self.shell_reconnect_timer = None

    def _schedule_reconnect(self):
        """投屏启动、adb 服务重启或通道切换导致 shell 意外退出时，自动重连。"""
        if not self.shell_wanted or self.shell_reconnect_timer is not None:
            return
        if self.shell_retry >= 15:
            self.log("终端多次自动重连失败，请检查 USB/网络后点输入框旁的“🔄 重连终端”。", "err")
            self.shell_retry = 0
            return
        self.shell_retry += 1
        delay = min(1200 * self.shell_retry, 5000)
        self.shell_reconnect_timer = self.after(delay, self._auto_reconnect)

    def _auto_reconnect(self):
        self.shell_reconnect_timer = None
        if not self.shell_wanted:
            return
        serial = self.current_serial()
        online = any(d["serial"] == serial and d["state"] == "device" for d in self.devices)
        if not serial or not online:
            # 设备尚未恢复，继续等待重试
            self._schedule_reconnect()
            return
        self.connect_shell(auto=True)

    def _set_input(self, text):
        self.cmd_entry.delete("1.0", "end")
        if text:
            self.cmd_entry.insert("1.0", text)
        self.cmd_entry.mark_set("insert", "end-1c")
        self.cmd_entry.see("insert")

    def send_command(self):
        cmd = self.cmd_entry.get("1.0", "end-1c")
        if not cmd.strip():
            return
        cmd = cmd.strip()
        self._set_input("")
        self.cmd_history.append(cmd)
        self.hist_index = len(self.cmd_history)
        self.execute_command(cmd)

    def execute_command(self, cmd, echo=True):
        """向当前设备发送一条 shell 命令；交互式 shell 优先，否则一次性执行。"""
        if echo:
            self._append_text("$ %s\n" % cmd, "cmd")
        if self.shell and self.shell.alive:
            if not self.shell.send(cmd + "\n"):
                # 连接已断：自动重连，但不自动重发命令（避免 reboot 等命令重复执行）
                self.log("终端连接已断开，正在自动重连；请重连后重新输入该命令。", "warn")
                self.shell_wanted = True
                self._schedule_reconnect()
        else:
            # 没有交互式 shell 时，用一次性命令执行
            serial = self.current_serial()
            if not serial:
                self.log("请先连接设备。", "err")
                return
            threading.Thread(target=self._one_shot_shell, args=(serial, cmd), daemon=True).start()

    def _one_shot_shell(self, serial, cmd):
        rc, out, err = run_cmd([self.adb_path, "-s", serial, "shell", cmd], timeout=60)
        if out:
            self.q.put(("out", out))
        if err:
            self.q.put(("out", err))

    def send_interrupt(self):
        if self.shell and self.shell.alive:
            self.shell.interrupt()
            self._append_text("^C\n", "warn")
            # 若 Ctrl+C 导致整个 shell 退出，shell_exit 会自动重连；
            # 这里仅提示可手动重连，不重复刷屏。
        else:
            self.log("终端未连接，正在重新连接…", "warn")
            self.reconnect_shell()

    def history_up(self, event=None):
        if not self.cmd_history:
            return
        self.hist_index = max(0, self.hist_index - 1)
        self._set_input(self.cmd_history[self.hist_index])
        return "break"

    def history_down(self, event=None):
        if not self.cmd_history:
            return
        self.hist_index = min(len(self.cmd_history), self.hist_index + 1)
        if self.hist_index == len(self.cmd_history):
            self._set_input("")
        else:
            self._set_input(self.cmd_history[self.hist_index])
        return "break"

    # ---------------- 快捷操作 ----------------
    def quick_action(self, key):
        if key == "toolbox":
            self.open_toolbox()
            return
        serial = self.current_serial()
        if key == "shot":
            self.do_screenshot()
            return
        if key == "apk":
            self.do_install_apk()
            return
        if key == "push":
            self.do_push()
            return
        if key == "pull":
            self.do_pull()
            return
        if not serial:
            messagebox.showwarning("提示", "请先连接并选择设备。")
            return

        cmd_map = {
            "info": "getprop ro.product.model; getprop ro.build.version.release; "
                    "getprop ro.product.cpu.abi; getprop ro.serialno; getprop ro.build.display.id",
            "netinfo": "ip addr show wlan0; ip addr show eth0; ip route",
            "logcat": "logcat -v time",
            "logcat_clear": "logcat -c && echo 日志缓冲区已清空",
            "wake": "input keyevent 224",
            "sleep": "input keyevent 223",
            "stayon": "svc power stayon true && echo 已设置充电时保持常亮",
            "stayoff": "svc power stayon false && echo 已取消常亮",
            "reboot": "reboot",
            "recovery": "reboot recovery",
        }
        cmd = cmd_map.get(key)
        if cmd:
            self._set_input(cmd)
            self.send_command()

    def peri_action(self, key):
        """外设 / 网络 / 摄像头 一键查询与相机调用。"""
        serial = self.current_serial()
        if not serial:
            messagebox.showwarning("提示", "请先连接并选择设备。")
            return

        usb_cmd = (
            'echo "===== USB 设备 / 集线器 ====="; '
            'for d in /sys/bus/usb/devices/*; do '
            '[ -f "$d/idVendor" ] || continue; '
            'vid=$(cat "$d/idVendor" 2>/dev/null); pid=$(cat "$d/idProduct" 2>/dev/null); '
            'name=$(cat "$d/product" 2>/dev/null); cls=$(cat "$d/bDeviceClass" 2>/dev/null); '
            'child=$(cat "$d/maxchild" 2>/dev/null); typ="USB设备"; '
            '[ "$cls" = "09" ] && typ="集线器HUB"; '
            'echo "$(basename "$d") [$typ] VID:PID=$vid:$pid 下行端口=$child 名称=$name"; '
            'done'
        )
        storage_cmd = (
            'echo "===== 块设备(U盘/SD/硬盘) ====="; cat /proc/partitions | grep -E "sd[a-z]|mmcblk[0-9]"; '
            'echo "===== 存储卷状态(sm) ====="; sm list-volumes all 2>/dev/null; '
            'echo "===== 可移动挂载(vfat/exfat/ntfs) ====="; mount | grep -iE "vfat|exfat|ntfs|udisk|usb|media_rw"; '
            'echo "===== 挂载目录 ====="; ls -l /storage 2>/dev/null; '
            'ls -l /mnt/media_rw 2>/dev/null; ls -l /mnt/usb_storage 2>/dev/null; '
            'echo "提示：若没有 public 卷、没有 sd 块设备、/mnt/media_rw 为空，说明当前未插入U盘或未被识别；插入后重新点本按钮。"'
        )
        serial_cmd = (
            'echo "===== USB串口节点 ====="; ls -l /dev/ttyUSB* /dev/ttyACM* 2>/dev/null; '
            'echo "说明：COM2/COM3 是 Windows 给USB串口分配的编号；安卓主板上对应 /dev/ttyUSB0、/dev/ttyACM0。" '
            'echo "当前无输出 = 没有USB转串口设备，或驱动未绑定到 ttyUSB/ttyACM。"'
        )
        net_cmd = (
            'echo "===== 网络接口 ====="; ip -4 addr show | grep -E "inet |^[0-9]+:"; '
            'echo "===== 路由 ====="; ip route; '
            'echo "===== DNS ====="; echo "dns1=$(getprop net.dns1) dns2=$(getprop net.dns2)"'
        )
        wifi_cmd = (
            'echo "===== WiFi ====="; dumpsys wifi 2>/dev/null | grep -E "mWifiInfo" | head -2; '
            'echo "===== 以太网 ====="; dumpsys ethernet 2>/dev/null | grep -iE "iface:|ipAddress|state" | head -8'
        )
        cam_info_cmd = (
            'echo "===== 摄像头(前/后) ====="; dumpsys media.camera 2>/dev/null | '
            'grep -E "Facing|Camera [0-9]+|Device version" | head -30; '
            'echo "===== 视频节点 /dev/videoN ====="; ls -l /dev/video* 2>/dev/null; '
            'echo "说明：Facing Front=前置、Back=后置；/dev/videoN 是视频设备节点(含ISP/编解码)，数量不等于摄像头个数。"; '
            'echo "===== 相机应用 ====="; pm list packages | grep -iE "camera"'
        )
        cmds = {
            "usb": usb_cmd,
            "storage": storage_cmd,
            "serial": serial_cmd,
            "net": net_cmd,
            "wifi": wifi_cmd,
            "camera_info": cam_info_cmd,
            "cam_photo": "am start -a android.media.action.STILL_IMAGE_CAMERA",
            "cam_video": "am start -a android.media.action.VIDEO_CAMERA",
            "cam_shutter": "input keyevent 27",
            "cam_record": "input keyevent 27",
            "all": 'echo "########## 一键全面体检 ##########"; ' + usb_cmd + "; "
                   + storage_cmd + "; " + net_cmd + "; " + cam_info_cmd,
        }

        # 文件管理器 / 相机控制台 / WiFi / U盘 走专用方法
        if key == "files":
            self.open_file_manager()
            return
        if key == "camera_window":
            self.open_camera_window()
            return
        if key == "wifi":
            self.show_wifi_detail()
            return
        if key == "storage":
            self.show_storage_detail()
            return

        # 相机控制类
        if key == "cam_photo":
            self.log("已打开拍照界面，可点【拍照】或在投屏窗口点快门。", "ok")
        elif key == "cam_video":
            self.log("已打开录像界面，点【录像 开始/停止】控制录制。", "ok")
        elif key == "cam_shutter":
            self.log("已发送快门键；若没反应，可在投屏窗口直接点屏幕快门（部分定制相机不响应按键）。", "dim")
        elif key == "cam_record":
            self.log("已发送录像快门键（开始/停止为同一个键）；若没反应请在投屏窗口点录制按钮。", "dim")
        elif key == "cam_switch":
            self.cam_facing = 1 - self.cam_facing
            facing = self.cam_facing
            label = "前置" if facing == 1 else "后置"
            self.log("切换到%s摄像头（重新打开相机）…" % label, "ok")
            self.execute_command(
                "am start -a android.media.action.STILL_IMAGE_CAMERA "
                "--ei android.intent.extras.CAMERA_FACING %d" % facing)
            return
        elif key == "cam_pull":
            self.open_camera_window()
            return

        self.execute_command(cmds[key])

    def open_file_manager(self, start_path="/"):
        serial = self.current_serial()
        if not serial:
            messagebox.showwarning("提示", "请先连接设备。")
            return
        FileManager(self, self.adb_path, serial, start_path=start_path)

    def open_toolbox(self):
        ToolboxWindow(self)

    def open_serial_terminal(self):
        serial = self.current_serial()
        if not serial:
            messagebox.showwarning("提示", "请先连接设备。")
            return
        SerialWindow(self, self.adb_path, serial)

    def open_camera_window(self):
        serial = self.current_serial()
        if not serial:
            messagebox.showwarning("提示", "请先连接设备。")
            return
        win = getattr(self, "_cam_win", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    if getattr(win, "serial", None) == serial:
                        win.lift()
                        win.focus_force()
                        return
                    win.destroy()
            except tk.TclError:
                pass
        self._cam_win = CameraWindow(self, self.adb_path, serial)

    def open_netcam_window(self):
        """网络摄像头抓取：纯电脑侧拉流，不要求连接安卓设备。"""
        win = getattr(self, "_netcam_win", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    win.lift()
                    win.focus_force()
                    return
                win.destroy()
            except tk.TclError:
                pass
        self._netcam_win = NetCamWindow(self)

    # ---------------- WiFi 详情 + 密码 ----------------
    def show_wifi_detail(self):
        serial = self.current_serial()
        if not serial:
            messagebox.showwarning("提示", "请先连接设备。")
            return
        self.log("正在读取 WiFi 信息与已保存密码…", "dim")
        threading.Thread(target=self._wifi_worker, args=(serial,), daemon=True).start()

    def _wifi_shell(self, serial, cmd, timeout=20):
        return run_cmd([self.adb_path, "-s", serial, "shell", cmd], timeout=timeout)

    @staticmethod
    def _rssi_quality(r):
        if r >= -50:
            return "极好"
        if r >= -60:
            return "良好"
        if r >= -70:
            return "一般"
        return "较弱"

    @staticmethod
    def _parse_wifi_config(xml):
        result = []
        if not xml:
            return result
        try:
            root = ET.fromstring(xml)
        except Exception:
            for block in re.findall(r"<Network>.*?</Network>", xml, re.S):
                def grab(name):
                    m = re.search(r'name="%s"[^>]*>(.*?)</string>' % name, block, re.S)
                    return m.group(1).replace("&quot;", "").strip('"') if m else ""
                s, p, k = grab("SSID"), grab("PreSharedKey"), grab("ConfigKey")
                if s:
                    result.append((s, p, k))
            return result
        for net in root.iter("Network"):
            ssid = pwd = key = ""
            for el in net.iter("string"):
                name = el.get("name")
                val = (el.text or "").replace("&quot;", "").strip('"')
                if name == "SSID":
                    ssid = val
                elif name == "PreSharedKey":
                    pwd = val
                elif name == "ConfigKey":
                    key = val
            if ssid:
                result.append((ssid, pwd, key))
        return result

    def _wifi_worker(self, serial):
        def emit(text, tag="ok"):
            self.q.put(("log", text, tag))
        try:
            _, uid, _ = self._wifi_shell(serial, "id -u")
            is_root = (uid or "").strip() == "0"
            _, wifi, _ = self._wifi_shell(serial, "dumpsys wifi | grep 'mWifiInfo' | head -1")
            _, net, _ = self._wifi_shell(
                serial,
                "ip -4 addr show wlan0 2>/dev/null | grep inet; "
                "ip route 2>/dev/null | grep default; "
                "echo DNS1=$(getprop net.dns1); echo DNS2=$(getprop net.dns2)")

            cfg_paths = [
                "/data/misc/apexdata/com.android.wifi/WifiConfigStore.xml",
                "/data/misc/wifi/WifiConfigStore.xml",
            ]
            cfg = ""
            if is_root:
                for p in cfg_paths:
                    _, c, _ = self._wifi_shell(serial, "cat %s 2>/dev/null" % p)
                    if "WifiConfigStoreData" in (c or ""):
                        cfg = c
                        break
            else:
                emit("读取 WiFi 密码需要 root。正在尝试 adb root（网络 ADB 可能短暂断开并自动重连）…", "warn")
                run_cmd([self.adb_path, "-s", serial, "root"], timeout=15)
                for _ in range(20):
                    time.sleep(1)
                    _, uid, _ = self._wifi_shell(serial, "id -u")
                    if (uid or "").strip() == "0":
                        is_root = True
                        break
                if is_root:
                    for p in cfg_paths:
                        _, c, _ = self._wifi_shell(serial, "cat %s 2>/dev/null" % p)
                        if "WifiConfigStoreData" in (c or ""):
                            cfg = c
                            break

            out = ["===== 当前 WiFi 连接 ====="]
            info = (wifi or "").strip()
            if info:
                def g(pat):
                    m = re.search(pat, info)
                    return m.group(1).strip() if m else ""
                ssid = g(r"SSID:\s*([^,]+)")
                bssid = g(r"BSSID:\s*([0-9a-fA-F:]+)")
                mac = g(r"MAC:\s*([0-9a-fA-F:]+)")
                rssi = g(r"RSSI:\s*(-?\d+)")
                link = g(r"Link speed:\s*([^,]+)")
                freq = g(r"Frequency:\s*([^,]+)")
                out.append("SSID：%s" % ssid)
                out.append("BSSID：%s    本机MAC：%s" % (bssid, mac))
                if rssi:
                    out.append("信号强度：%s dBm（%s）" % (rssi, self._rssi_quality(int(rssi))))
                if link:
                    out.append("连接速率：%s" % link)
                if freq:
                    band = "5GHz" if freq.startswith("5") else ("2.4GHz" if freq.startswith("2") else freq)
                    out.append("频段：%s（%s）" % (freq, band))
            else:
                out.append("未连接 WiFi（或 WiFi 未开启）。")
            out.append("")
            out.append("===== IP / 网关 / DNS =====")
            out.append((net or "").strip() or "无")
            out.append("")
            out.append("===== 已保存 WiFi 与密码 =====")
            nets = self._parse_wifi_config(cfg)
            if nets:
                for ssid, pwd, sec in nets:
                    out.append("SSID：%s    密码：%s    类型：%s"
                               % (ssid, pwd or "（无/未保存）", sec or "WPA/WPA2"))
            elif not is_root:
                out.append("未获取到密码：需要 root 权限。可在“串口调试终端”点“获取root”后重试。")
            else:
                out.append("配置中没有已保存网络，或该 ROM 对密码做了加密。")
            emit("\n".join(out), "ok")
        except Exception as e:
            emit("读取 WiFi 信息失败：%s" % e, "err")

    # ---------------- U 盘 / 移动存储 ----------------
    def show_storage_detail(self):
        serial = self.current_serial()
        if not serial:
            messagebox.showwarning("提示", "请先连接设备。")
            return
        self.log("正在检测 U 盘 / 移动存储…", "dim")
        threading.Thread(target=self._storage_worker, args=(serial,), daemon=True).start()

    def _storage_worker(self, serial):
        def emit(text, tag="ok"):
            self.q.put(("log", text, tag))

        def sh(cmd, timeout=20):
            return run_cmd([self.adb_path, "-s", serial, "shell", cmd], timeout=timeout)

        try:
            _, part, _ = sh("cat /proc/partitions | grep -E 'sd[a-z]|nvme' || true")
            _, vol, _ = sh("sm list-volumes all 2>/dev/null")
            _, mnt, _ = sh("mount | grep -iE 'vfat|exfat|ntfs|media_rw|usb_storage|udisk' || true")
            _, rw, _ = sh("ls -la /mnt/media_rw 2>/dev/null; echo ---; ls -la /storage 2>/dev/null")

            has_sd = bool(re.search(r"\bsd[a-z]\d*", part or ""))
            public_lines = [l for l in (vol or "").splitlines() if "public" in l.lower()]
            mounted_media = [l for l in (mnt or "").splitlines() if l.strip()]

            out = ["===== 块设备（U盘/移动硬盘） =====",
                   (part or "").strip() or "无 sd*/nvme 块设备（未识别到 U 盘）",
                   "", "===== 存储卷状态 (sm) =====",
                   (vol or "").strip() or "无",
                   "", "===== 已挂载的可移动文件系统 =====",
                   "\n".join(mounted_media) if mounted_media else "无 vfat/exfat/ntfs 挂载",
                   "", "===== 挂载目录 /mnt/media_rw 与 /storage =====",
                   (rw or "").strip()]

            # 尝试挂载未挂载的 public 卷（root）
            for line in public_lines:
                m = re.search(r"(public:\d+)", line)
                if m and "mounted" not in line.lower():
                    vid = m.group(1)
                    emit("发现未挂载的公共卷 %s，尝试挂载…" % vid, "warn")
                    rc, o, e = sh("sm mount %s 2>&1" % vid)
                    detail = (o + e).strip()
                    out.append("挂载 %s：%s" % (vid, detail or ("成功" if rc == 0 else "失败")))

            if not has_sd and not public_lines and not mounted_media:
                out += ["",
                        "【结论】当前没有检测到 U 盘/移动硬盘。请：",
                        "1) 确认 U 盘已插好、USB 口供电正常（必要时用带供电的 HUB）；",
                        "2) 格式化为 FAT32/exFAT（NTFS 部分主板不支持写入）；",
                        "3) 插入后等 2~3 秒再点本按钮。",
                        "若已插入仍无，多为 USB OTG/供电/线材或驱动问题。"]
            emit("\n".join(out), "ok")
        except Exception as e:
            emit("检测存储失败：%s" % e, "err")

    def do_screenshot(self):
        serial = self.current_serial()
        if not serial:
            messagebox.showwarning("提示", "请先连接设备。")
            return
        out_dir = self.cfg.get("screenshot_dir") or SHOT_DIR_DEFAULT
        os.makedirs(out_dir, exist_ok=True)
        fname = "截图_%s.png" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(out_dir, fname)
        self.log("正在截图…")
        threading.Thread(target=self._shot_worker, args=(serial, path), daemon=True).start()

    def _shot_worker(self, serial, path):
        rc, data, err = run_cmd(
            [self.adb_path, "-s", serial, "exec-out", "screencap", "-p"],
            timeout=30, binary=True)
        if rc == 0 and isinstance(data, bytes) and data.startswith(b"\x89PNG"):
            with open(path, "wb") as f:
                f.write(data)
            self.q.put(("log", "截图已保存：%s" % path, "ok"))
            self.q.put(("open_file", path))
        else:
            self.q.put(("log", "截图失败：%s" % (err or "未知错误"), "err"))

    def do_install_apk(self):
        serial = self.current_serial()
        if not serial:
            messagebox.showwarning("提示", "请先连接设备。")
            return
        path = filedialog.askopenfilename(title="选择 APK 安装包",
                                          filetypes=[("Android 安装包", "*.apk"), ("所有文件", "*.*")])
        if not path:
            return
        self.log("正在安装：%s（覆盖安装，保留数据）" % os.path.basename(path))
        threading.Thread(target=self._install_worker, args=(serial, path), daemon=True).start()

    def _install_worker(self, serial, path):
        rc, out, err = run_cmd(
            [self.adb_path, "-s", serial, "install", "-r", path], timeout=180)
        text = (out + "\n" + err).strip()
        if "Success" in text:
            self.q.put(("log", "APK 安装成功。", "ok"))
        else:
            self.q.put(("log", "安装结果：%s" % text, "warn"))

    def do_push(self):
        serial = self.current_serial()
        if not serial:
            messagebox.showwarning("提示", "请先连接设备。")
            return
        choice = messagebox.askyesnocancel(
            "推送内容",
            "“是”：选择一个或多个文件（如 APK）\n"
            "“否”：选择整个文件夹\n"
            "“取消”：放弃")
        if choice is None:
            return
        if choice:
            locals_ = list(filedialog.askopenfilenames(
                title="选择要推送的文件（可多选，如 APK）"))
        else:
            folder = filedialog.askdirectory(title="选择要推送的文件夹")
            locals_ = [folder] if folder else []
        if not locals_:
            return
        picker = RemoteDirPicker(self, self.adb_path, serial,
                                 start="/sdcard/Download",
                                 title="选择推送目标目录")
        self.wait_window(picker)
        remote = picker.result
        if not remote:
            return
        dest = remote.rstrip("/") + "/"
        self.log("正在推送 %d 项到 %s …" % (len(locals_), dest))
        threading.Thread(target=self._push_multi_worker,
                         args=(serial, locals_, dest), daemon=True).start()

    def _push_multi_worker(self, serial, locals_, dest):
        ok = 0
        failed = []
        for local in locals_:
            name = os.path.basename(local.rstrip("/\\"))
            rc, out, err = run_cmd(
                [self.adb_path, "-s", serial, "push", local, dest], timeout=1800)
            if rc == 0:
                ok += 1
            else:
                failed.append(name)
        if not failed:
            self.q.put(("log", "推送完成：%d 项 → %s" % (ok, dest), "ok"))
        else:
            self.q.put(("log", "推送完成 %d/%d，失败：%s"
                        % (ok, len(locals_), "、".join(failed[:5])), "err"))

    def do_pull(self):
        # 打开可视化文件管理器，在里面浏览、勾选后拉取
        self.open_file_manager()

    # ---------------- 投屏 ----------------
    def toggle_scrcpy(self):
        if self.scrcpy_proc and self.scrcpy_proc.poll() is None:
            self._stop_scrcpy()
        else:
            self._start_scrcpy()

    def _start_scrcpy(self):
        serial = self.current_serial()
        if not serial:
            messagebox.showwarning("提示", "请先连接并选择设备。")
            return
        if not self.scrcpy_path or not os.path.isfile(self.scrcpy_path):
            messagebox.showerror("缺少 scrcpy", "未找到内置投屏组件 scrcpy.exe，安装包可能不完整。")
            return

        self._save_ui_cfg()
        args = [self.scrcpy_path, "-s", serial]
        if self.v_stay.get():
            args.append("--stay-awake")
        if self.v_off.get():
            args.append("--turn-screen-off")
        if self.v_full.get():
            args.append("--fullscreen")
        if self.v_top.get():
            args.append("--always-on-top")
        size = self.size_var.get()
        if size and size != "原始":
            args += ["--max-size", size]
        bitrate = self.bitrate_var.get().strip()
        if bitrate:
            args += ["--video-bit-rate", "%sM" % bitrate]
        title = self.title_var.get().strip()
        if title:
            args += ["--window-title", title]
        extra = self.extra_var.get().strip()
        if extra:
            args += extra.split()

        # 默认不写投屏日志；仅在“启用运行日志”时落盘，便于客户按需排查
        log_path = ""
        if self.cfg.get("enable_log_file"):
            d = ensure_log_dir()
            if d:
                log_path = os.path.join(
                    d, "scrcpy_%s.log" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        try:
            self.scrcpy_log = open(log_path, "wb") if log_path else None
            env = dict(os.environ)
            if self.adb_path:
                adb_dir = os.path.dirname(self.adb_path)
                # 让 scrcpy 使用与终端完全相同的 adb，避免版本不一致重启服务踢断 shell
                env["ADB"] = self.adb_path
                env["PATH"] = adb_dir + os.pathsep + env.get("PATH", "")
            self.scrcpy_proc = subprocess.Popen(
                args,
                stdout=self.scrcpy_log if self.scrcpy_log else subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
                creationflags=NO_WINDOW, env=env)
        except Exception as e:
            if self.scrcpy_log:
                try:
                    self.scrcpy_log.close()
                except Exception:
                    pass
                self.scrcpy_log = None
            self.log("启动投屏失败：%s" % e, "err")
            return

        self.btn_cast.configure(text="■ 停止投屏")
        if log_path:
            self.status_var.set("投屏中…（日志：%s）" % os.path.basename(log_path))
            self.log("投屏已启动：%s（日志 %s）。终端可同时使用；若键盘输入进了投屏画面，"
                     "请用鼠标点一下下方终端输入框。" % (serial, log_path), "ok")
        else:
            self.status_var.set("投屏中…")
            self.log("投屏已启动：%s。终端可同时使用；若键盘输入进了投屏画面，"
                     "请用鼠标点一下下方终端输入框。" % serial, "ok")
        # 投屏启动后若终端原本连着，保持其连接；不做任何关闭操作
        self.after(800, self._check_scrcpy)

    def _check_scrcpy(self):
        if self.scrcpy_proc is None:
            return
        rc = self.scrcpy_proc.poll()
        if rc is None:
            self.after(800, self._check_scrcpy)
        else:
            self.btn_cast.configure(text="▶ 一键投屏")
            self.status_var.set("投屏已结束（退出码 %s）" % rc)
            if rc != 0:
                if self.scrcpy_log:
                    self.log("投屏进程退出，退出码 %s，可查看日志：%s" %
                             (rc, self.scrcpy_log.name), "warn")
                else:
                    self.log("投屏进程退出，退出码 %s。如需排查，请先在"
                             "「设置 → 运行设置」勾选“启用运行日志”后重新投屏。" % rc, "warn")
            if self.scrcpy_log:
                try:
                    self.scrcpy_log.close()
                except Exception:
                    pass
            self.scrcpy_log = None
            self.scrcpy_proc = None

    def _stop_scrcpy(self):
        if not self.scrcpy_proc:
            return
        try:
            self.scrcpy_proc.terminate()
            try:
                self.scrcpy_proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.scrcpy_proc.kill()
        except Exception:
            pass
        self.btn_cast.configure(text="▶ 一键投屏")
        self.log("投屏已停止。", "dim")

    # ---------------- 队列与自动刷新 ----------------
    def _poll_queue(self):
        try:
            while True:
                kind, data, *rest = self.q.get_nowait()
                if kind == "out":
                    self._append_shell_output(data)
                elif kind == "log":
                    tag = rest[0] if rest else "dim"
                    self.log(data, tag)
                elif kind == "devices":
                    self.update_devices(data)
                elif kind == "shell_exit":
                    was_active = self.shell is not None
                    if self.shell:
                        self.shell.alive = False
                        self.shell = None
                    self.btn_shell.configure(text="连接终端")
                    if was_active and self.shell_wanted:
                        # 投屏/adb 重启/通道切换等导致的意外断开：自动重连
                        self.log("终端连接中断（可能是投屏启动或 adb 服务重启），正在自动重连…", "warn")
                        self._schedule_reconnect()
                    elif was_active:
                        self.log("Shell 连接已断开。", "dim")
                elif kind == "set_ip":
                    self.ip_var.set(data)
                elif kind == "open_file":
                    try:
                        os.startfile(data)
                    except Exception:
                        pass
        except queue.Empty:
            pass
        self.after(100, self._poll_queue)

    def _auto_refresh(self):
        if self.auto_var.get() and self.adb_path:
            self.refresh_devices(auto=True)
        self.auto_timer = self.after(4000, self._auto_refresh)

    def on_close(self):
        try:
            self._save_ui_cfg()
            self.shell_wanted = False
            self._cancel_reconnect()
            self.close_shell()
            self._stop_scrcpy()
            # 关闭内置 adb 服务，释放 _MEI 临时目录，避免退出警告与下次端口残留
            if self.adb_path:
                try:
                    subprocess.run([self.adb_path, "kill-server"],
                                   capture_output=True, timeout=4,
                                   creationflags=NO_WINDOW)
                except Exception:
                    pass
        finally:
            self._close_op_log()
            self.destroy()


def main():
    # 固定 Windows 任务栏分组与图标，避免被归到 Python/默认图标
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "ADBScreenAssistant.App")
    except Exception:
        pass
    app = App()
    app.protocol("WM_DELETE_WINDOW", app.on_close)
    app.mainloop()


if __name__ == "__main__":
    main()
