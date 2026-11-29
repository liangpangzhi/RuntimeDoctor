# -*- coding: utf-8 -*-
"""
运行库检测与修复工具（内网离线版 v3.6）作者: liangpangzhi
Python + PySide6 实现，可打包为单个 exe，运行期不访问网络。
v3.0: 参考 GiliSoft 风格重构界面（侧边栏导航 + 卡片列表），新增字体修复。
"""
import os
import sys
import glob
import html
import json
import shutil
import subprocess
import winreg
import xml.etree.ElementTree as ET
from datetime import datetime

GUI_OK = True
try:
    from PySide6.QtCore import Qt, QThread, Signal, QSize
    from PySide6.QtWidgets import (
        QApplication, QMainWindow, QWidget, QFrame, QSizePolicy,
        QTreeWidget, QTreeWidgetItem, QTableWidget, QTableWidgetItem,
        QTextEdit, QStatusBar, QMessageBox, QFileDialog, QVBoxLayout,
        QHBoxLayout, QLabel, QPushButton, QCheckBox, QListWidget,
        QListWidgetItem, QButtonGroup, QAbstractItemView
    )
    try:
        from PySide6.QtGui import QAction, QFont, QCursor, QIcon, QPixmap
    except ImportError:
        from PySide6.QtWidgets import QAction, QFont, QCursor
        from PySide6.QtGui import QIcon, QPixmap
except ImportError:
    try:
        from PyQt5.QtCore import Qt, QThread, QSize, pyqtSignal as Signal
        from PyQt5.QtWidgets import (
            QApplication, QMainWindow, QWidget, QFrame, QSizePolicy,
            QTreeWidget, QTreeWidgetItem, QTableWidget, QTableWidgetItem,
            QTextEdit, QStatusBar, QMessageBox, QFileDialog, QVBoxLayout,
            QHBoxLayout, QLabel, QPushButton, QCheckBox, QListWidget,
            QListWidgetItem, QButtonGroup, QAbstractItemView, QAction, QFont, QCursor
        )
        from PyQt5.QtGui import QIcon, QPixmap
    except ImportError:
        GUI_OK = False

OK, MISSING, WARN, UNKNOWN = "正常", "缺失", "建议修复", "未知"
CREATE_NO_WINDOW = 0x08000000

if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
    _BUNDLE = getattr(sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    _BUNDLE = APP_DIR


def icon_path(name="app_icon.png"):
    """图标资源路径：打包后位于 _MEIPASS，源码运行时位于脚本目录。"""
    for base in (_BUNDLE, APP_DIR):
        p = os.path.join(base, name)
        if os.path.isfile(p):
            return p
    return os.path.join(_BUNDLE, name)


PKG_DIR = os.path.join(APP_DIR, "RuntimePackages")
FONTS_DIR = os.path.join(PKG_DIR, "Fonts")
FONT_REG_KEY = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
WINDIR = os.environ.get("WINDIR", r"C:\Windows")
SYSTEM32 = os.path.join(WINDIR, "System32")
SYSWOW64 = os.path.join(WINDIR, "SysWOW64")
SYSTEM_FONTS = os.path.join(WINDIR, "Fonts")
IS64 = os.environ.get("PROCESSOR_ARCHITEW6432") in ("AMD64", "ARM64") or \
       os.environ.get("PROCESSOR_ARCHITECTURE") in ("AMD64", "ARM64")
if not os.path.isdir(SYSWOW64):
    SYSWOW64 = SYSTEM32


def log_line(msg):
    print("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), msg), flush=True)


# --------------------------- 注册表 / 工具 ---------------------------

def reg_values(path):
    result = {}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as k:
            i = 0
            while True:
                try:
                    name, value, _ = winreg.EnumValue(k, i)
                    result[name] = value
                    i += 1
                except OSError:
                    break
    except Exception:
        pass
    return result


def uninstall_names():
    names = []
    for p in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
              r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, p) as root:
                i = 0
                while True:
                    try:
                        sub = winreg.EnumKey(root, i)
                        i += 1
                    except OSError:
                        break
                    vals = reg_values(p + "\\" + sub)
                    dn = vals.get("DisplayName")
                    if dn and dn not in names:
                        names.append(dn)
        except Exception:
            pass
    return names


def make_result(category, name, state, detail, package_id="", advice=""):
    return {
        "category": category, "name": name, "state": state,
        "detail": detail, "package_id": package_id, "advice": advice
    }


# --------------------------- 扫描逻辑 ---------------------------

# package_id 约定：
#   "vcXXXX_YYYY" = 有官方安装包，走 manifest 安装
#   "gamedll"     = 走游戏 DLL 合集部署（含 VC80/VC90 DLL，用于 2005/2008）
VC_FAMILIES = [
    ("Visual C++ 2005 (8.0)", "vc2005", "2005", ["msvcp80.dll", "msvcr80.dll"], "gamedll"),
    ("Visual C++ 2008 (9.0)", "vc2008", "2008", ["msvcp90.dll", "msvcr90.dll"], "gamedll"),
    ("Visual C++ 2010 (10.0)", "vc2010", "2010", ["msvcp100.dll", "msvcr100.dll"], "vc2010"),
    ("Visual C++ 2012 (11.0)", "vc2012", "2012", ["msvcp110.dll", "msvcr110.dll"], "vc2012"),
    ("Visual C++ 2013 (12.0)", "vc2013", "2013", ["msvcp120.dll", "msvcr120.dll"], "vc2013"),
    ("Visual C++ 2015-2022 (14.x)", "vc2022", "2022",
     ["msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll"], "vc2022"),
]


def _vc_package(pid, arch):
    """根据家族 pid 与架构返回可实际修复的包 id，None 表示无可用离线包。"""
    if pid == "gamedll":
        return "gamedll"
    if pid in ("vc2012", "vc2013"):
        # 官方直链失效，但游戏 DLL 合集已包含 msvcp110/120 等
        return "gamedll"
    return pid + "_" + arch


# 仅 64 位运行库包含的 DLL：vcruntime140_1.dll 为 x64 专属（x86 安装包不含，
# 微软组件存储 WinSxS 的 x86_*vcruntime140* 组件也无此文件），对 x86 不检查
X64_ONLY_DLLS = {"vcruntime140_1.dll"}


def scan_vc(names):
    out = []
    for label, pid, year, dlls, fix_pkg in VC_FAMILIES:
        registered = any(year in n for n in names)
        for arch, directory in (("x86", SYSWOW64),):
            missing = [d for d in dlls
                       if d not in X64_ONLY_DLLS
                       and not os.path.isfile(os.path.join(directory, d))]
            state = OK if not missing else (MISSING if pid == "vc2022" else WARN)
            detail = ("运行库 DLL 齐全" if not missing else "缺失: " + ", ".join(missing))
            if registered:
                detail += "；注册表已登记"
            out.append(make_result("VC++ 运行库", "%s (%s)" % (label, arch), state,
                                   detail, _vc_package(fix_pkg, arch),
                                   "无需处理" if state == OK else "从离线包部署对应架构运行库"))
        if IS64:
            missing = [d for d in dlls if not os.path.isfile(os.path.join(SYSTEM32, d))]
            state = OK if not missing else (MISSING if pid == "vc2022" else WARN)
            detail = ("运行库 DLL 齐全" if not missing else "缺失: " + ", ".join(missing))
            if registered:
                detail += "；注册表已登记"
            out.append(make_result("VC++ 运行库", "%s (x64)" % label, state,
                                   detail, _vc_package(fix_pkg, "x64"),
                                   "无需处理" if state == OK else "从离线包部署 x64 运行库"))
    return out


def release_to_version(r):
    for threshold, ver in ((528049, "4.8.1"), (528040, "4.8"), (461808, "4.7.2"),
                           (461308, "4.7.1"), (460798, "4.7"), (394802, "4.6.2"),
                           (394254, "4.6.1"), (393295, "4.6"), (379893, "4.5.2"),
                           (378675, "4.5.1"), (378389, "4.5")):
        if r >= threshold:
            return ver
    return "4.0 或更低"


def scan_dotnet_framework():
    out = []
    base = r"SOFTWARE\Microsoft\NET Framework Setup\NDP"
    vals = reg_values(base)
    if not vals and not reg_values(base + r"\v4\Full"):
        out.append(make_result(".NET Framework", ".NET Framework", MISSING,
                               "未发现 NDP 注册表项", "net48", "安装 .NET Framework 4.8 离线包"))
        return out
    # Win10/11 上 .NET 2.0/3.5 同属 CLR 2.0，由"NetFx3 可选功能"一并提供，
    # 因此统一映射到 net35 修复包（enable-net35.cmd）。
    for key, label, min_sp in (("v2.0.50727", "2.0 SP2", 2),
                               ("v3.5", "3.5 SP1", 1)):
        v = reg_values(base + "\\" + key)
        if not v:
            out.append(make_result(".NET Framework", label, WARN,
                                   "未发现注册表项 " + key + "（Win10/11 需启用 NetFx3 可选功能）",
                                   "net35", "启用 .NET 3.5（同时提供 2.0）"))
            continue
        installed = int(v.get("Install", 0) or 0)
        sp = int(v.get("SP", 0) or 0)
        if installed == 1 and sp >= min_sp:
            out.append(make_result(".NET Framework", label, OK, "已安装，SP=%d" % sp, "", "无需处理"))
        else:
            out.append(make_result(".NET Framework", label, WARN,
                                   "版本/补丁级别不足 (Install=%d, SP=%d)" % (installed, sp),
                                   "net35", "启用 .NET 3.5（同时提供 2.0）"))
    v4 = reg_values(base + r"\v4\Full")
    release = int(v4.get("Release", 0) or 0)
    if release <= 0:
        out.append(make_result(".NET Framework", "4.x", MISSING,
                               "未检测到 Release 值", "net48", "安装 .NET Framework 4.8"))
    else:
        ver = release_to_version(release)
        state = OK if release >= 528040 else WARN
        out.append(make_result(".NET Framework", ver, state, "Release=%d" % release,
                               "" if state == OK else "net48",
                               "无需处理" if state == OK else "建议升级到 4.8"))
    return out


def scan_dotnet_core():
    out = []
    core, desktop = set(), set()
    try:
        p = subprocess.run(["dotnet", "--list-runtimes"], capture_output=True,
                           timeout=8, creationflags=CREATE_NO_WINDOW)
        text = (p.stdout or b"").decode("utf-8", errors="replace")
    except Exception:
        text = ""
    for line in text.replace("\r", "").split("\n"):
        line = line.strip()
        parts = line.split()
        if len(parts) < 2:
            continue
        major = parts[1].split(".")[0]
        if line.lower().startswith("microsoft.netcore.app"):
            core.add(major)
        elif line.lower().startswith("microsoft.windowsdesktop.app"):
            desktop.add(major)
    for arch in ("x64", "x86"):
        prefix = "SOFTWARE\\WOW6432Node\\dotnet" if (arch == "x86" and IS64) else "SOFTWARE\\dotnet"
        for fx, bucket in (("Microsoft.NETCore.App", core),
                           ("Microsoft.WindowsDesktop.App", desktop)):
            base = prefix + "\\Setup\\InstalledVersions\\" + arch + "\\sharedfx\\" + fx
            for k in reg_values(base):
                if k:
                    bucket.add(k.split(".")[0])
    installed = sorted(core | desktop, key=lambda x: (len(x), x))
    if not installed:
        out.append(make_result(".NET 运行时", ".NET 6-10 运行时", WARN,
                               "未检测到 .NET 6-10 / Core 运行时（离线包已内置 6/7/8/9/10）",
                               "dotnet8full", "按需安装对应版本 Runtime / Desktop Runtime"))
        return out
    out.append(make_result(".NET 运行时", "已装主版本", OK,
                           "Core/Desktop: " + ", ".join(installed), "", "无需处理"))
    for ver in (6, 7, 8, 9, 10):
        v = str(ver)
        has_c, has_d = v in core, v in desktop
        if has_c and has_d:
            out.append(make_result(".NET 运行时", ".NET %d Runtime+Desktop" % ver, OK,
                                   "Core 与 Desktop 均已安装", "", "无需处理"))
        elif has_d:
            out.append(make_result(".NET 运行时", ".NET %d Runtime" % ver, WARN,
                                   "已装 Desktop，缺 Core 运行时",
                                   "dotnet%dcore" % ver, "安装 .NET %d Runtime (x64+x86)" % ver))
        elif has_c:
            out.append(make_result(".NET 运行时", ".NET %d Desktop Runtime" % ver, WARN,
                                   "已装 Core，缺 Desktop 运行时",
                                   "dotnet%ddesktop" % ver, "安装 .NET %d Desktop Runtime (x64+x86)" % ver))
        else:
            out.append(make_result(".NET 运行时", ".NET %d Runtime+Desktop" % ver, WARN,
                                   "该版本未安装（离线包已内置）",
                                   "dotnet%dfull" % ver, "按需安装 .NET %d (x64+x86)" % ver))
    return out


def scan_game_runtimes():
    """游戏周边运行库：OpenAL / XNA Framework / WebView2。"""
    out = []

    # OpenAL：检查 openal32.dll 在系统目录的登记
    ok86 = os.path.isfile(os.path.join(SYSWOW64, "openal32.dll"))
    ok64 = not IS64 or os.path.isfile(os.path.join(SYSTEM32, "openal32.dll"))
    out.append(make_result("游戏运行库", "OpenAL 音频运行库",
                           OK if (ok86 and ok64) else MISSING,
                           "openal32.dll 已安装" if (ok86 and ok64)
                           else "缺失（部分游戏需要，如 Minecraft / 老游戏）",
                           "" if (ok86 and ok64) else "openal", "从离线包静默安装"))

    # XNA Framework 4.0：查卸载注册表
    xna_ok = False
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                k = winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                                   0, winreg.KEY_READ | view)
                i = 0
                while True:
                    try:
                        sub = winreg.OpenKey(k, winreg.EnumKey(k, i))
                        name = winreg.QueryValueEx(sub, "DisplayName")[0]
                        if "XNA Framework" in str(name):
                            xna_ok = True
                            break
                        i += 1
                    except OSError:
                        break
                    except Exception:
                        i += 1
                winreg.CloseKey(k)
            except Exception:
                pass
            if xna_ok:
                break
        if xna_ok:
            break
    out.append(make_result("游戏运行库", "XNA Framework 4.0",
                           OK if xna_ok else MISSING,
                           "已安装" if xna_ok else "缺失（XNA 时代独立游戏需要）",
                           "" if xna_ok else "xna", "从离线包静默安装"))

    # WebView2：EdgeUpdate Clients 注册表（Evergreen Runtime）
    wv2_ok = False
    wv2_ver = ""
    for key_path in (r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
                     r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"):
        try:
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path)
            wv2_ver = winreg.QueryValueEx(k, "pv")[0]
            winreg.CloseKey(k)
            if wv2_ver:
                wv2_ok = True
                break
        except Exception:
            continue
    out.append(make_result("游戏运行库", "Microsoft WebView2 运行时",
                           OK if wv2_ok else WARN,
                           "已安装 " + wv2_ver if wv2_ok else "缺失（部分新游戏/应用需要）",
                           "" if wv2_ok else "webview2", "从离线包静默安装"))
    return out


DX_LEGACY = ["d3dx9_43.dll", "d3dx10_43.dll", "d3dx11_43.dll",
             "d3dcompiler_43.dll", "d3dcompiler_47.dll", "xinput1_3.dll", "xaudio2_7.dll"]


def scan_directx():
    out = []
    ver = reg_values(r"SOFTWARE\Microsoft\DirectX").get("Version", "")
    out.append(make_result("DirectX", "DirectX 版本", OK if ver else WARN,
                           str(ver) if ver else "未读取到版本注册表项",
                           "" if ver else "directx9", "无需处理" if ver else "安装 DirectX 运行时"))
    # DX12/DX11/DX10/DX9 核心组件为 Windows 系统组件（微软无独立再分发安装包），
    # 只检测在位状态；dx12 不存在则提示升级系统而非安装
    core_checks = ("d3d12.dll", "d3d11.dll", "d3d10.dll", "d3d9.dll", "dxgi.dll")
    core_missing = [d for d in core_checks
                    if not os.path.isfile(os.path.join(SYSTEM32, d))]
    if core_missing:
        out.append(make_result("DirectX", "D3D 核心组件 (DX9-DX12)", MISSING,
                               "缺失: " + ", ".join(core_missing),
                               "directx9" if "d3d9.dll" in core_missing else "",
                               "核心组件随系统提供，缺失请运行 Windows 更新或 sfc /scannow"))
    else:
        out.append(make_result("DirectX", "D3D 核心组件 (DX9-DX12)", OK,
                               "d3d9 / d3d10 / d3d11 / d3d12 / dxgi 全部在位（系统组件）",
                               "", "无需处理"))
    legacy_missing = []
    for d in DX_LEGACY:
        if not os.path.isfile(os.path.join(SYSWOW64, d)) or \
           (IS64 and not os.path.isfile(os.path.join(SYSTEM32, d))):
            legacy_missing.append(d)
    out.append(make_result("DirectX", "D3DX / XInput / XAudio 旧组件",
                           OK if not legacy_missing else WARN,
                           "齐全" if not legacy_missing else "缺失: " + ", ".join(legacy_missing),
                           "" if not legacy_missing else "directxdll",
                           "无需处理" if not legacy_missing else "部署旧版 DirectX DLL"))
    return out


GAME_DLL_GROUPS = [
    ("D3DX9 (24-43)", "DirectX 9 扩展库 (d3dx9_XX.dll)",
     ["d3dx9_%d.dll" % i for i in range(24, 44)]),
    ("D3DX10 (33-43)", "DirectX 10 扩展库 (d3dx10_XX.dll)",
     ["d3dx10_%d.dll" % i for i in range(33, 44)]),
    ("D3DX11 (42-43)", "DirectX 11 扩展库 (d3dx11_XX.dll)",
     ["d3dx11_42.dll", "d3dx11_43.dll"]),
    ("D3DCompiler (33-47)", "HLSL 着色器编译器",
     ["d3dcompiler_%d.dll" % i for i in range(33, 44)] + ["d3dcompiler_47.dll"]),
    ("XInput (1.1-1.4/9.1.0)", "Xbox 手柄输入",
     ["xinput1_1.dll", "xinput1_2.dll", "xinput1_3.dll", "xinput1_4.dll", "xinput9_1_0.dll"]),
    ("XAudio2 (0-9)", "XAudio2 音频",
     ["xaudio2_%d.dll" % i for i in range(10)]),
    ("DirectX 基础组件", "DDraw / DInput / DSound / D3DXOf",
     ["ddraw.dll", "ddrawex.dll", "dinput.dll", "dinput8.dll", "dsound.dll", "d3dxof.dll"]),
    ("VC++ 2015-2022 运行库", "msvcp140 / vcruntime140 / concrt140 / vccorlib140",
     ["msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "vcruntime140.dll",
      "vcruntime140_1.dll", "concrt140.dll", "vccorlib140.dll"]),
    ("VC++ 2010-2013 运行库", "msvcp/msvcr 100/110/120",
     ["msvcp100.dll", "msvcr100.dll", "msvcp110.dll", "msvcr110.dll",
      "msvcp120.dll", "msvcr120.dll"]),
]


def scan_game_dlls():
    out = []
    for label, desc, dlls in GAME_DLL_GROUPS:
        has32 = any(os.path.isfile(os.path.join(SYSWOW64, d)) for d in dlls)
        has64 = not IS64 or any(os.path.isfile(os.path.join(SYSTEM32, d)) for d in dlls)
        if has32 and has64:
            out.append(make_result("游戏常用 DLL", label + " — " + desc, OK,
                                   "已安装可用版本", "", "无需处理"))
            continue
        missing = []
        if not has32:
            missing.append("32 位")
        if not has64:
            missing.append("64 位")
        out.append(make_result("游戏常用 DLL", label + " — " + desc, MISSING,
                               "缺失: " + ", ".join(missing) + "（离线包含 %d 个版本可部署）" % len(dlls),
                               "gamedll", "从离线包部署游戏 DLL 合集"))
    return out


COMMON_DLLS = [
    ("msvcp140.dll", "VC++ 2015-2022 C++ 运行库", "vc2022_x86"),
    ("vcruntime140.dll", "VC++ 2015-2022 C 运行库", "vc2022_x86"),
    ("concrt140.dll", "VC++ 并发运行库", "vc2022_x64"),
    ("api-ms-win-crt-runtime-l1-1-0.dll", "通用 CRT (UCRT)", "vc2022_x86"),
    ("msvcp120.dll", "VC++ 2013 运行库", "vc2013_x86"),
    ("msvcr120.dll", "VC++ 2013 运行库", "vc2013_x86"),
    ("d3dcompiler_47.dll", "DirectX 着色器编译器", "directxdll"),
    ("d3dx9_43.dll", "DirectX 9 扩展库", "directxdll"),
    ("xinput1_3.dll", "Xbox 控制器输入", "directxdll"),
    ("xaudio2_7.dll", "XAudio2 音频", "directxdll"),
]


def scan_dlls():
    out = []
    for dll, desc, pid in COMMON_DLLS:
        # Win10/11 上 api-ms-win-crt-* 是 API Set 虚拟 DLL，物理文件本就不存在于
        # System32/SysWOW64，实际功能由 ucrtbase.dll 提供 → 以 ucrtbase.dll 判定
        if dll.startswith("api-ms-win-crt"):
            ok86 = os.path.isfile(os.path.join(SYSWOW64, "ucrtbase.dll"))
            ok64 = not IS64 or os.path.isfile(os.path.join(SYSTEM32, "ucrtbase.dll"))
            if ok86 and ok64:
                out.append(make_result("常见 DLL", dll + " — " + desc, OK,
                                       "UCRT 正常（ucrtbase.dll 提供；API Set 虚拟映射无物理文件）",
                                       "", "无需处理"))
                continue
        ok86 = os.path.isfile(os.path.join(SYSWOW64, dll))
        ok64 = not IS64 or os.path.isfile(os.path.join(SYSTEM32, dll))
        if ok86 and ok64:
            out.append(make_result("常见 DLL", dll + " — " + desc, OK,
                                   "System32 / SysWOW64 均存在", "", "无需处理"))
        else:
            miss = []
            if not ok86:
                miss.append("SysWOW64")
            if not ok64:
                miss.append("System32")
            out.append(make_result("常见 DLL", dll + " — " + desc, WARN,
                                   "缺失于: " + ", ".join(miss), pid,
                                   "通过离线包修复对应运行库"))
    return out


# --------------------------- 字体扫描与修复 ---------------------------

def load_font_manifest():
    path = os.path.join(PKG_DIR, "fonts.xml")
    if not os.path.isfile(path):
        return [], "未找到字体清单: " + path
    try:
        tree = ET.parse(path)
        fonts = []
        for node in tree.getroot().findall("font"):
            a = node.attrib
            f = {
                "file": a.get("file", ""),
                "regname": a.get("regname", ""),
                "display": a.get("display", a.get("file", "")),
                "group": a.get("group", "gongwen"),
            }
            if f["file"]:
                fonts.append(f)
        return fonts, "已加载 %d 款字体定义" % len(fonts)
    except Exception as exc:
        return [], "字体清单解析失败: %s" % exc


def font_installed(font, reg_vals=None):
    """字体是否已安装：检查系统/用户 Fonts 目录及 HKLM/HKCU 注册表登记。"""
    dest = os.path.join(SYSTEM_FONTS, font["file"])
    if os.path.isfile(dest):
        return True
    user_font = os.path.join(os.environ.get("USERPROFILE", ""),
                             r"AppData\Local\Microsoft\Windows\Fonts", font["file"])
    if os.path.isfile(user_font):
        return True
    if reg_vals is None:
        reg_vals = reg_values(FONT_REG_KEY)
        reg_vals = dict(reg_vals)
        # 合并当前用户字体注册表
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, FONT_REG_KEY) as uk:
                i = 0
                while True:
                    try:
                        n, v, _ = winreg.EnumValue(uk, i)
                        reg_vals.setdefault(n, v)
                        i += 1
                    except OSError:
                        break
        except Exception:
            pass
    regname = font["regname"]
    if regname in reg_vals:
        v = reg_vals[regname]
        if os.path.isabs(v):
            return os.path.isfile(v)
        return os.path.isfile(os.path.join(SYSTEM_FONTS, v)) or os.path.isfile(user_font)
    return False


GROUP_LABELS = {
    "gongwen": "公文字体",
    "shouxie": "手写 / 书法字体",
    "pixian": "像素 / 点阵字体",
    "riyu": "日文字体",
    "guanggao": "广告 / 设计字体",
    "english": "西文字体",
}


def scan_fonts():
    fonts, msg = load_font_manifest()
    if not fonts:
        return [make_result("字体", "字体清单", WARN, msg, "", "检查 RuntimePackages/fonts.xml")]
    reg_vals = reg_values(FONT_REG_KEY)
    out = []
    groups = {}
    for f in fonts:
        groups.setdefault(f["group"], []).append(f)
    for group, items in groups.items():
        label = GROUP_LABELS.get(group, group)
        missing = [f["display"] for f in items if not font_installed(f, reg_vals)]
        installed = len(items) - len(missing)
        if not missing:
            out.append(make_result("字体", "%s (%d 款)" % (label, len(items)), OK,
                                   "全部已安装", "", "无需处理"))
        else:
            detail = "已装 %d/%d，缺失 %d 款: %s" % (
                installed, len(items), len(missing), ", ".join(missing[:6]) +
                (" 等" if len(missing) > 6 else ""))
            out.append(make_result("字体", "%s (%d 款)" % (label, len(items)), MISSING,
                                   detail, "font_" + group, "从离线包安装缺失字体"))
    return out


def install_fonts_group(pid, log):
    group = pid.split("_", 1)[1] if "_" in pid else ""
    fonts, msg = load_font_manifest()
    if not fonts:
        log("跳过字体安装：" + msg)
        return False
    targets = [f for f in fonts if f["group"] == group]
    if not targets:
        log("未找到字体组: " + group)
        return False
    ok = 0
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, FONT_REG_KEY, 0,
                            winreg.KEY_SET_VALUE) as key:
            for f in targets:
                src = os.path.join(FONTS_DIR, f["file"])
                if not os.path.isfile(src):
                    log("  缺少字体文件: " + f["file"])
                    continue
                if font_installed(f):
                    log("  已安装，跳过: " + f["display"])
                    ok += 1
                    continue
                dest = os.path.join(SYSTEM_FONTS, f["file"])
                try:
                    shutil.copy2(src, dest)
                    winreg.SetValueEx(key, f["regname"], 0, winreg.REG_SZ, f["file"])
                    log("  已安装字体: " + f["display"])
                    ok += 1
                except Exception as exc:
                    log("  字体安装失败 %s: %s" % (f["display"], exc))
    except Exception as exc:
        log("无法写入字体注册表（需管理员权限）: " + str(exc))
        return False
    log("字体组 %s：完成 %d/%d 款" % (GROUP_LABELS.get(group, group), ok, len(targets)))
    return ok > 0


def run_scan(progress=None):
    def report(msg):
        if progress:
            progress(msg)
        else:
            log_line(msg)
    report("正在扫描 VC++ 运行库...")
    results = scan_vc(uninstall_names())
    report("正在扫描 .NET Framework...")
    results += scan_dotnet_framework()
    report("正在扫描 .NET 运行时...")
    results += scan_dotnet_core()
    report("正在扫描 DirectX...")
    results += scan_directx()
    report("正在扫描游戏周边运行库...")
    results += scan_game_runtimes()
    report("正在扫描常见 DLL...")
    results += scan_dlls()
    report("正在扫描游戏常用 DLL...")
    results += scan_game_dlls()
    report("正在扫描字体...")
    results += scan_fonts()
    report("扫描完成，共 %d 项" % len(results))
    return results


# --------------------------- 离线包管理 ---------------------------

def load_manifest():
    packages = {}
    path = os.path.join(PKG_DIR, "manifest.xml")
    if not os.path.isfile(path):
        return packages, "未找到清单: " + path
    try:
        tree = ET.parse(path)
        for node in tree.getroot().findall("package"):
            a = node.attrib
            packages[a.get("id", "")] = {
                "id": a.get("id", ""), "name": a.get("name", ""),
                "file": a.get("file", ""), "args": a.get("args", ""),
                "dllcopy": a.get("dllcopy", "false") == "true",
                "target": a.get("target", ""), "url": a.get("url", "")
            }
        packages.pop("", None)
        return packages, "已加载 %d 个离线包定义" % len(packages)
    except Exception as exc:
        return {}, "清单解析失败: %s" % exc


def package_ready(pkg):
    pattern = pkg["file"]
    if not pattern:
        return False
    if "*" in pattern:
        return len(glob.glob(os.path.join(PKG_DIR, pattern))) > 0
    return os.path.isfile(os.path.join(PKG_DIR, pattern))


def install_package(pkg, log):
    if not package_ready(pkg):
        log("跳过 %s：缺少包文件 %s" % (pkg["name"], pkg["file"]))
        return "skip"
    try:
        if pkg["dllcopy"]:
            files = glob.glob(os.path.join(PKG_DIR, pkg["file"]))
            target = pkg["target"]
            dest_dir = SYSWOW64 if target == "syswow64" else SYSTEM32
            n = 0
            locked = []
            for f in files:
                dest = os.path.join(dest_dir, os.path.basename(f))
                try:
                    shutil.copy2(f, dest)
                    n += 1
                except Exception as exc:
                    # 单个 DLL 被进程占用属于常见情况，不阻断其余部署
                    locked.append(os.path.basename(f))
                    log("  [占用跳过] %s (%s)" % (os.path.basename(f), exc))
            log("%s：已部署 %d/%d 个 DLL 到 %s" % (pkg["name"], n, len(files), dest_dir))
            if locked:
                log("  提示: %d 个 DLL 被占用，重启后再点修复即可覆盖" % len(locked))
            return n > 0
        exe = os.path.join(PKG_DIR, pkg["file"])
        args = pkg["args"].split()
        cmd = ["cmd", "/c", exe] + args if exe.lower().endswith((".cmd", ".bat")) else [exe] + args
        log("安装: %s %s" % (pkg["name"], pkg["args"]))
        p = subprocess.run(cmd, cwd=PKG_DIR, creationflags=CREATE_NO_WINDOW,
                           timeout=600, capture_output=True)
        out = (p.stdout or b"").decode("gbk", errors="replace").strip()
        err = (p.stderr or b"").decode("gbk", errors="replace").strip()
        if out:
            for line in out.splitlines()[-6:]:
                log("  " + line)
        if err:
            for line in err.splitlines()[-4:]:
                log("  [err] " + line)
        log("完成: %s，退出码=%d" % (pkg["name"], p.returncode))
        combined = out + "\n" + err
        # .NET 3.5 无安装源：环境缺源，标记"跳过"而非"失败"
        if exe.lower().endswith("enable-net35.cmd") and (
                "RESULT=NOSOURCE" in combined or "no installation source" in combined.lower()):
            log("跳过: 系统缺少 .NET 3.5 安装源，请提供 sources\\sxs")
            return "skip"
        # 0=成功, 3010/1641=需重启；1638=系统已登记其他版本（安装器未做任何修改）
        if p.returncode == 1638:
            log("跳过: 系统已登记其他版本的此组件，安装器未做修改（不是故障）")
            return "skip"
        if p.returncode in (0, 3010, 1641):
            # 修复效果验证：VC++ 2015-2022 安装后确认核心 DLL 是否真正就位；
            # vcruntime140_1.dll 仅存在于 x64 安装包，x86 以 vcruntime140/msvcp140 为准；
            # 同版本安装器可能不执行修复 → 自动补一轮 /repair 修复模式
            if pkg.get("id") in ("vc2022_x86", "vc2022_x64"):
                if pkg["id"] == "vc2022_x86":
                    arch_dir, label, checks = SYSWOW64, "SysWOW64", ("vcruntime140.dll", "msvcp140.dll")
                else:
                    arch_dir, label, checks = SYSTEM32, "System32", ("vcruntime140.dll", "vcruntime140_1.dll")
                absent = [d for d in checks if not os.path.isfile(os.path.join(arch_dir, d))]
                if not absent:
                    log("验证: 核心运行库 DLL (%s) 已就位" % label)
                else:
                    log("常规安装未补齐 %s，自动尝试修复模式 (/repair)..." % ", ".join(absent))
                    try:
                        p2 = subprocess.run([exe, "/repair", "/quiet", "/norestart"],
                                            cwd=PKG_DIR, creationflags=CREATE_NO_WINDOW,
                                            timeout=600, capture_output=True)
                        log("修复模式退出码=%d" % p2.returncode)
                    except Exception as exc2:
                        log("修复模式执行异常: %s" % exc2)
                    still = [d for d in checks if not os.path.isfile(os.path.join(arch_dir, d))]
                    if not still:
                        log("验证: 核心运行库 DLL 已补齐")
                    else:
                        log("警告: 修复模式后仍缺失 %s，建议在系统'应用'中卸载 VC++ 2015-2022 "
                            "(%s) 后重新执行修复" % (", ".join(still),
                                                    "x86" if pkg["id"] == "vc2022_x86" else "x64"))
            return True
        # 安装包退出码非 0 但未匹配到已知成功码，记为失败并保留输出供诊断
        return False
    except Exception as exc:
        log("安装 %s 失败: %s" % (pkg["name"], exc))
        return False


# --------------------------- 报表导出 ---------------------------

def export_report(results, path, machine):
    rows = []
    for r in results:
        rows.append("<tr><td>%s</td><td>%s</td><td class='%s'>%s</td><td>%s</td><td>%s</td></tr>" % (
            html.escape(r["category"]), html.escape(r["name"]),
            {"正常": "ok", "缺失": "missing", "建议修复": "warn", "未知": "unknown"}.get(r["state"], ""),
            html.escape(r["state"]), html.escape(r["detail"]), html.escape(r["advice"])))
    doc = """<!DOCTYPE html><html><head><meta charset='utf-8'><title>运行库检测报告</title>
<style>body{font-family:'Microsoft YaHei',sans-serif;margin:24px;color:#222}
table{border-collapse:collapse;width:100%%;font-size:13px}th,td{border:1px solid #ccc;padding:6px 9px;text-align:left}
th{background:#f2f2f2}.ok{color:#0a7d28}.missing{color:#c00;font-weight:bold}.warn{color:#b8860b}</style>
</head><body><h1>运行库检测报告</h1><p>计算机: %s<br/>时间: %s</p>
<table><tr><th>类别</th><th>项目</th><th>状态</th><th>详情</th><th>建议</th></tr>%s</table></body></html>""" % (
        html.escape(machine), datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "\n".join(rows))
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)


# --------------------------- 图形界面 ---------------------------

STYLE_SHEET = """
QMainWindow { background: #f5f6fb; }
QWidget#central { background: #f5f6fb; }
QFrame#sidebar { background: #ffffff; border-right: 1px solid #ececf3; }
QLabel#logoMain { font-size: 15px; font-weight: bold; color: #23233a; }
QLabel#logoSub { font-size: 12px; color: #6b6b82; }
QFrame#navItem { background: transparent; border-radius: 10px;
                 border-left: 4px solid transparent; }
QFrame#navItem[selected="true"] { background: #f0eaff; border-left: 4px solid #7c4dff; }
QFrame#navItem[selected="true"] QLabel#navText { color: #6d28d9; font-weight: bold; }
QFrame#navItem[selected="true"] QLabel#navIcon { color: #7c4dff; }
QFrame#navItem:hover { background: #f7f4ff; }
QLabel#navIcon { font-size: 17px; color: #8b5cf6; min-width: 24px; }
QLabel#navText { font-size: 14px; color: #3d3d52; }
QLabel#badge { background: #ff4d4f; color: #ffffff; border-radius: 10px;
               min-width: 26px; padding: 2px 9px; font-size: 12px; font-weight: bold;
               qproperty-alignment: AlignCenter; }
QLabel#badgeZero { background: #e6e6ef; color: #9a9aab; border-radius: 10px;
                   min-width: 26px; padding: 2px 9px; font-size: 12px;
                   qproperty-alignment: AlignCenter; }
QFrame#navSep { background: #ececf3; }
QFrame#mainCard { background: #ffffff; border-radius: 12px; border: 1px solid #ececf3; }
QLabel#heroCircle { background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
                    stop:0 #b18cff, stop:1 #7c4dff);
                    color: #ffffff; font-size: 30px; font-weight: bold;
                    border-radius: 34px; min-width: 68px; max-width: 68px;
                    min-height: 68px; max-height: 68px; qproperty-alignment: AlignCenter; }
QLabel#heroTitle { font-size: 22px; font-weight: bold; color: #23233a; }
QLabel#heroStat { font-size: 13px; color: #7a7a8c; }
QLabel#descText { font-size: 12px; color: #9a9aab; }
QPushButton#primaryBtn { background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                         stop:0 #a06bff, stop:1 #7c4dff);
                         color: #ffffff; border: none; border-radius: 20px;
                         min-width: 150px; min-height: 40px;
                         padding: 0 34px; font-size: 14px; font-weight: bold; }
QPushButton#primaryBtn:hover { background: #7542f5; }
QPushButton#primaryBtn:pressed { background: #6532e0; }
QPushButton#toolBtn { background: #ffffff; color: #5b5b70; border: 1px solid #e2e2ec;
                      border-radius: 8px; min-height: 32px;
                      padding: 0 18px; font-size: 13px; }
QPushButton#toolBtn:hover { background: #f7f4ff; border-color: #c9b6ff; color: #7c4dff; }
QCheckBox#selectAll { font-size: 12px; color: #7a7a8c; }
QListWidget#resultList { background: transparent; border: none; }
QListWidget#resultList::item { border-bottom: 1px solid #f2f2f7; padding: 8px 4px; }
QCheckBox#itemCheck { spacing: 0; }
QCheckBox#itemCheck::indicator { width: 17px; height: 17px; border-radius: 4px;
                                 border: 1px solid #c9c9da; background: #ffffff; }
QCheckBox#itemCheck::indicator:hover { border-color: #8b5cf6; }
QCheckBox#itemCheck::indicator:checked { background: #7c4dff; border: 1px solid #7c4dff; }
QCheckBox#itemCheck::indicator:unchecked { background: #ffffff; }
QCheckBox#itemCheck::indicator:disabled { background: #f0f0f4; border: 1px solid #e2e2ec; }
QLabel#resultOk { background: #22c55e; color: #ffffff; border-radius: 11px;
                  min-width: 22px; max-width: 22px; min-height: 22px; max-height: 22px;
                  font-size: 13px; font-weight: bold; qproperty-alignment: AlignCenter; }
QLabel#resultMiss { background: #ff4d4f; color: #ffffff; border-radius: 11px;
                    min-width: 22px; max-width: 22px; min-height: 22px; max-height: 22px;
                    font-size: 13px; font-weight: bold; qproperty-alignment: AlignCenter; }
QLabel#resultWarn { background: #f59e0b; color: #ffffff; border-radius: 11px;
                    min-width: 22px; max-width: 22px; min-height: 22px; max-height: 22px;
                    font-size: 13px; font-weight: bold; qproperty-alignment: AlignCenter; }
QLabel#resultName { font-size: 13px; color: #35354a; }
QLabel#resultDetail { font-size: 12px; color: #9a9aab; }
QLabel#resultCat { font-size: 12px; color: #8b5cf6; background: #f5f0ff;
                   border-radius: 9px; padding: 3px 9px; }
QLabel#resultState { font-size: 12px; font-weight: bold; color: #c9c9d4; }
QTextEdit#logArea { background: #fafaff; border: 1px solid #ececf3; border-radius: 8px;
                    font-size: 12px; color: #5b5b70; padding: 6px; }
QStatusBar { background: transparent; color: #9a9aab; font-size: 12px; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 0; }
QScrollBar::handle:vertical { background: #d8d8e4; border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: #b8a8ea; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
"""

# 左侧导航按"修复的组件类型"分组（每类组件一个入口，语义清晰、互不重叠）
# 已取消"手动修复"模块：每个模块视图下用各自的"修复本模块"按钮处理。
NAV_ITEMS = [
    ("all",      "⊙", "一键修复"),
    ("vc",       "❖", "VC++ 运行库"),
    ("netfx",    "▣", ".NET Framework"),
    ("netcore",  "▤", ".NET 运行时"),
    ("dx",       "◈", "DirectX / 系统DLL"),
    ("game",     "◉", "游戏常用 DLL"),
    ("font",     "文", "字体修复"),
]

# 每个视图对应的结果类别；None 代表显示全部
NAV_FILTER = {
    "all": None,
    "vc": ("VC++ 运行库",),
    "netfx": (".NET Framework",),
    "netcore": (".NET 运行时",),
    "dx": ("DirectX", "常见 DLL"),
    "game": ("游戏常用 DLL", "游戏运行库"),
    "font": ("字体",),
}

# 每个模块对应的修复按钮文案（仅"一键修复"视图显示"一键修复"）
NAV_ACTION_LABEL = {
    "all": "一键修复",
    "vc": "修复 VC++ 运行库",
    "netfx": "修复 .NET Framework",
    "netcore": "修复 .NET 运行时",
    "dx": "修复 DirectX / 系统DLL",
    "game": "修复 游戏常用 DLL",
    "font": "修复 字体",
}


if GUI_OK:
  class ScanThread(QThread):
      progress = Signal(str)
      finished = Signal(list)

      def run(self):
          try:
              res = run_scan(lambda m: self.progress.emit(m))
              self.finished.emit(res)
          except Exception as exc:
              self.progress.emit("扫描异常: %s" % exc)
              self.finished.emit([])


  class NavItem(QFrame):
      clicked = Signal(str)

      def __init__(self, key, icon, text, parent=None):
          super().__init__(parent)
          self.key = key
          self.setObjectName("navItem")
          self.setCursor(QCursor(Qt.PointingHandCursor))
          self.setFixedHeight(44)
          lay = QHBoxLayout(self)
          lay.setContentsMargins(10, 4, 8, 4)
          lay.setSpacing(8)
          ic = QLabel(icon)
          ic.setObjectName("navIcon")
          ic.setFixedWidth(24)
          tx = QLabel(text)
          tx.setObjectName("navText")
          tx.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
          self.badge = QLabel("0")
          self.badge.setObjectName("badgeZero")
          self.badge.setMinimumWidth(26)
          lay.addWidget(ic)
          lay.addWidget(tx, 1)
          lay.addWidget(self.badge)

      def set_badge(self, n):
          self.badge.setText(str(n))
          self.badge.setObjectName("badge" if n > 0 else "badgeZero")
          self.badge.style().unpolish(self.badge)
          self.badge.style().polish(self.badge)

      def set_selected(self, v):
          self.setProperty("selected", "true" if v else "false")
          self.style().unpolish(self)
          self.style().polish(self)

      def mousePressEvent(self, event):
          self.clicked.emit(self.key)


  class ResultItem(QWidget):
      """可勾选的扫描结果行：复选框 + 状态图标 + 分类 + 名称 + 详情。"""
      def __init__(self, r, parent=None):
          super().__init__(parent)
          self.result = r
          self.fixable = r["state"] in (MISSING, WARN) and bool(r["package_id"])
          self.setFixedHeight(58)
          lay = QHBoxLayout(self)
          lay.setContentsMargins(10, 6, 10, 6)
          lay.setSpacing(10)

          self.check = QCheckBox()
          self.check.setObjectName("itemCheck")
          self.check.setFixedWidth(18)
          self.check.setChecked(True)
          self.check.setEnabled(self.fixable)
          self.check.setToolTip("勾选后点【修复本模块】仅处理选中的项目" if self.fixable
                                else "该项目无需修复")

          mark = QLabel("✓" if r["state"] == OK else ("!" if r["state"] == MISSING else "?"))
          mark.setObjectName("resultOk" if r["state"] == OK else
                             ("resultMiss" if r["state"] == MISSING else "resultWarn"))

          cat = QLabel(r["category"])
          cat.setObjectName("resultCat")
          cat.setFixedWidth(118)
          cat.setAlignment(Qt.AlignCenter)

          body = QFrame()
          bl = QVBoxLayout(body)
          bl.setContentsMargins(0, 0, 0, 0)
          bl.setSpacing(2)
          name = QLabel(r["name"])
          name.setObjectName("resultName")
          name.setWordWrap(True)
          detail = QLabel(r["detail"])
          detail.setObjectName("resultDetail")
          detail.setWordWrap(True)
          bl.addWidget(name)
          bl.addWidget(detail)

          advice = QLabel(r["state"] if r["state"] != OK else "")
          advice.setObjectName("resultState")
          advice.setFixedWidth(52)
          advice.setAlignment(Qt.AlignCenter)

          lay.addWidget(self.check)
          lay.addWidget(mark)
          lay.addWidget(cat)
          lay.addWidget(body, 1)
          lay.addWidget(advice)


  class MainWindow(QMainWindow):
      def __init__(self):
          super().__init__()
          self.setWindowTitle("运行库检测与修复工具 v3.6  [内网离线版]  by liangpangzhi")
          ip = icon_path()
          if os.path.isfile(ip):
              self.setWindowIcon(QIcon(ip))
          self.resize(1080, 720)
          self.setMinimumSize(900, 600)
          self.setStyleSheet(STYLE_SHEET)
          self.results = []
          self.current_view = "all"
          self.fix_done = False
          self.packages, msg = load_manifest()
          self.fonts, fmsg = load_font_manifest()
          self.build_ui()
          self.append_log("[离线包] " + msg)
          self.append_log("[离线包] " + fmsg)
          self.append_log("提示: 点工具栏【扫描缺失组件】开始检测，再点右侧修复按钮执行修复。")

      def build_ui(self):
          central = QWidget()
          central.setObjectName("central")
          self.setCentralWidget(central)
          root = QHBoxLayout(central)
          root.setContentsMargins(0, 0, 0, 0)
          root.setSpacing(0)

          # ---------- 左侧导航栏 ----------
          sidebar = QFrame()
          sidebar.setObjectName("sidebar")
          sidebar.setFixedWidth(252)
          sl = QVBoxLayout(sidebar)
          sl.setContentsMargins(16, 22, 12, 16)
          sl.setSpacing(6)

          logo = QFrame()
          ll = QHBoxLayout(logo)
          ll.setContentsMargins(0, 0, 0, 0)
          ll.setSpacing(8)
          logoicon = QLabel()
          ip = icon_path()
          if os.path.isfile(ip):
              pm = QPixmap(ip).scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation)
              logoicon.setPixmap(pm)
          logoicon.setFixedSize(40, 40)
          logoicon.setAlignment(Qt.AlignCenter)
          logoicon.setStyleSheet("background: transparent;")
          ltext = QFrame()
          lt = QVBoxLayout(ltext)
          lt.setContentsMargins(0, 0, 0, 0)
          lt.setSpacing(0)
          a = QLabel("内网离线版")
          a.setObjectName("logoMain")
          b = QLabel("运行库修复工具")
          b.setObjectName("logoSub")
          lt.addWidget(a)
          lt.addWidget(b)
          ll.addWidget(logoicon)
          ll.addWidget(ltext, 1)
          sl.addWidget(logo)
          sl.addSpacing(18)

          self.nav_items = {}
          for key, icon, text in NAV_ITEMS:
              item = NavItem(key, icon, text)
              item.clicked.connect(self.switch_view)
              sl.addWidget(item)
              self.nav_items[key] = item
          sl.addStretch(1)

          # 离线包目录入口（从工具栏移至左侧菜单底部）
          sep = QFrame()
          sep.setObjectName("navSep")
          sep.setFixedHeight(1)
          sl.addWidget(sep)
          pkg_item = NavItem("pkgdir", "▤", "离线包目录")
          pkg_item.badge.setVisible(False)
          pkg_item.setToolTip("打开离线包所在目录（RuntimePackages）")
          pkg_item.clicked.connect(lambda _k: self.open_pkg())
          sl.addWidget(pkg_item)

          ver = QLabel("v3.6 · 内网离线版\nby liangpangzhi")
          ver.setObjectName("logoSub")
          ver.setAlignment(Qt.AlignCenter)
          sl.addWidget(ver)
          root.addWidget(sidebar)

          # ---------- 右侧主区域 ----------
          main = QWidget()
          ml = QVBoxLayout(main)
          ml.setContentsMargins(20, 18, 20, 14)
          ml.setSpacing(12)
          root.addWidget(main, 1)

          hero = QFrame()
          hero.setObjectName("mainCard")
          hl = QHBoxLayout(hero)
          hl.setContentsMargins(24, 20, 24, 20)
          hl.setSpacing(18)
          self.heroIcon = QLabel("✓")
          self.heroIcon.setObjectName("heroCircle")
          htext = QFrame()
          ht = QVBoxLayout(htext)
          ht.setContentsMargins(0, 0, 0, 0)
          ht.setSpacing(6)
          self.heroTitle = QLabel("准备检测")
          self.heroTitle.setObjectName("heroTitle")
          self.heroStat = QLabel("点击下方按钮开始扫描系统运行库")
          self.heroStat.setObjectName("heroStat")
          ht.addWidget(self.heroTitle)
          ht.addWidget(self.heroStat)
          hl.addWidget(self.heroIcon)
          hl.addWidget(htext, 1)
          self.actionBtn = QPushButton("一键修复")
          self.actionBtn.setObjectName("primaryBtn")
          self.actionBtn.setFixedHeight(40)
          self.actionBtn.clicked.connect(self.on_action)
          hl.addWidget(self.actionBtn)
          ml.addWidget(hero)

          toolbar = QFrame()
          tl = QHBoxLayout(toolbar)
          tl.setContentsMargins(2, 0, 2, 0)
          desc = QLabel("软件自动扫描系统关键 DLL、运行库与字体，离线包可修复缺失项。")
          desc.setObjectName("descText")
          tl.addWidget(desc, 1)
          scan_btn = QPushButton("扫描缺失组件")
          scan_btn.setObjectName("toolBtn")
          scan_btn.clicked.connect(self.do_scan)
          tl.addWidget(scan_btn)
          ml.addWidget(toolbar)

          card = QFrame()
          card.setObjectName("mainCard")
          cl = QVBoxLayout(card)
          cl.setContentsMargins(14, 10, 14, 10)
          cl.setSpacing(6)
          top = QFrame()
          topl = QHBoxLayout(top)
          topl.setContentsMargins(0, 0, 0, 0)
          self.selectAll = QCheckBox("全选")
          self.selectAll.setObjectName("selectAll")
          self.selectAll.setChecked(True)
          self.selectAll.stateChanged.connect(self.on_select_all)
          self.listHint = QLabel("共 0 项")
          self.listHint.setObjectName("descText")
          topl.addWidget(self.selectAll)
          topl.addStretch(1)
          topl.addWidget(self.listHint)
          cl.addWidget(top)
          self.list = QListWidget()
          self.list.setObjectName("resultList")
          self.list.setSelectionMode(QAbstractItemView.NoSelection)
          cl.addWidget(self.list, 1)
          ml.addWidget(card, 1)

          self.log = QTextEdit()
          self.log.setObjectName("logArea")
          self.log.setReadOnly(True)
          self.log.setFixedHeight(88)
          ml.addWidget(self.log)

          self.status = QStatusBar()
          self.setStatusBar(self.status)
          self.status.showMessage("就绪")
          self.nav_items["all"].set_selected(True)
          self.update_action_btn()

      # ---------- 界面逻辑 ----------
      def append_log(self, text):
          if text:
              self.log.append("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), text))

      def switch_view(self, key):
          self.current_view = key
          for k, item in self.nav_items.items():
              item.set_selected(k == key)
          # 切换模块后退出"修复完成"态，允许对其它模块继续修复
          was_done = getattr(self, "fix_done", False)
          self.fix_done = False
          if was_done and self.heroTitle.text() == "修复完成":
              self.heroTitle.setText("检测完成")
              self.heroStat.setText("共检测 %d 项　请在本模块勾选后修复" % len(self.results))
          self.update_action_btn()
          self.refresh_list()

      def update_action_btn(self):
          """根据当前模块与扫描状态设置主按钮文案。"""
          if getattr(self, "fix_done", False):
              self.actionBtn.setText("完成")
          elif not self.results:
              self.actionBtn.setText("扫描缺失组件")
          else:
              self.actionBtn.setText(NAV_ACTION_LABEL.get(self.current_view, "修复本模块"))

      def do_scan(self):
          self.status.showMessage("扫描中...")
          self.heroTitle.setText("正在检测...")
          self.append_log("开始扫描...")
          self.thread = ScanThread(self)
          self.thread.progress.connect(self.append_log)
          self.thread.finished.connect(self.on_scan_done)
          self.thread.start()

      def on_scan_done(self, results):
          self.results = results
          missing = sum(1 for r in results if r["state"] == MISSING)
          warn = sum(1 for r in results if r["state"] == WARN)
          self.heroTitle.setText("检测完成")
          self.heroStat.setText("共检测 %d 项　缺失 %d 项　建议修复 %d 项" % (len(results), missing, warn))
          self.fix_done = False
          self.update_action_btn()
          for key, item in self.nav_items.items():
              cats = NAV_FILTER.get(key)
              if cats is None:
                  n = missing + warn
              else:
                  n = sum(1 for r in results if r["category"] in cats and r["state"] in (MISSING, WARN))
              item.set_badge(n)
          self.refresh_list()
          self.status.showMessage("扫描完成: 共 %d 项，缺失 %d，建议修复 %d" % (len(results), missing, warn))

      def refresh_list(self):
          self.list.clear()
          self.result_items = []  # (ResultItem, result) 供勾选/修复使用
          cats = NAV_FILTER.get(self.current_view)
          if cats is None:
              shown = list(self.results)
          else:
              shown = [r for r in self.results if r["category"] in cats]
          if self.current_view == "all":
              pending = [r for r in shown if r["state"] in (MISSING, WARN)]
              if pending:
                  shown = pending
          if not shown:
              empty = QLabel("此分类暂无项目。点【扫描缺失组件】开始检测。")
              empty.setObjectName("descText")
              empty.setAlignment(Qt.AlignCenter)
              it = QListWidgetItem(self.list)
              it.setSizeHint(QSize(200, 80))
              self.list.addItem(it)
              self.list.setItemWidget(it, empty)
              self.listHint.setText("共 0 项")
              return
          for r in shown:
              w = ResultItem(r)
              it = QListWidgetItem(self.list)
              it.setSizeHint(w.sizeHint())
              w.check.stateChanged.connect(self.update_selection_hint)
              self.list.addItem(it)
              self.list.setItemWidget(it, w)
              self.result_items.append((w, r))
          self.selectAll.blockSignals(True)
          self.selectAll.setChecked(True)
          self.selectAll.blockSignals(False)
          self.update_selection_hint()

      def on_select_all(self, state):
          on = state == Qt.Checked
          for w, r in getattr(self, "result_items", []):
              if w.fixable:
                  w.check.blockSignals(True)
                  w.check.setChecked(on)
                  w.check.blockSignals(False)
          self.update_selection_hint()

      def update_selection_hint(self, *_):
          total = len(getattr(self, "result_items", []))
          selected = sum(1 for w, r in getattr(self, "result_items", [])
                         if w.fixable and w.check.isChecked())
          fixable = sum(1 for w, r in getattr(self, "result_items", []) if w.fixable)
          if fixable:
              self.listHint.setText("共 %d 项　待修复 %d 项　已选 %d 项" % (total, fixable, selected))
          else:
              self.listHint.setText("共 %d 项　无需修复" % total)

      def on_action(self):
          if getattr(self, "fix_done", False):
              self.close()
              return
          if not self.results:
              self.do_scan()
              return
          self.do_fix()

      def do_fix(self):
          todo = {}
          alias = {
              "directxdll": ["directxdll_x86", "directxdll_x64"],
              "gamedll": ["directxdll_x86", "directxdll_x64"],
          }
          # .NET 6/7/8/9：把"某版本"展开成 x64+x86 的 Desktop/Core 安装包
          for _v in (6, 7, 8, 9, 10):
              alias["dotnet%ddesktop" % _v] = ["dotnet%ddesktop_x64" % _v, "dotnet%ddesktop_x86" % _v]
              alias["dotnet%dcore" % _v] = ["dotnet%dcore_x64" % _v, "dotnet%dcore_x86" % _v]
              alias["dotnet%dfull" % _v] = ["dotnet%ddesktop_x64" % _v, "dotnet%ddesktop_x86" % _v,
                                            "dotnet%dcore_x64" % _v, "dotnet%dcore_x86" % _v]
          # 旧标识兼容：dotnet8desktop -> x64+x86
          alias["dotnet8desktop"] = ["dotnet8desktop_x64", "dotnet8desktop_x86"]
          # 仅修复当前列表中「已勾选」的待修复项（用户可自行取消勾选）
          selected = [(w, r) for w, r in getattr(self, "result_items", [])
                      if w.fixable and w.check.isChecked()]
          if not selected:
              QMessageBox.information(self, "提示",
                                      "没有选中待修复项。\n请勾选列表中带复选框的项目后再点修复按钮。")
              return
          no_pkg = []
          for w, r in selected:
              pid = r["package_id"]
              if pid.startswith("font_"):
                  todo.setdefault(pid, {"name": GROUP_LABELS.get(pid.split("_", 1)[1], "字体"), "font": True})
              else:
                  real_pids = [p for p in alias.get(pid, [pid]) if p in self.packages]
                  if not real_pids:
                      no_pkg.append(r["name"])
                      continue
                  for real_pid in real_pids:
                      todo.setdefault(real_pid, self.packages[real_pid])
          if not todo:
              QMessageBox.information(self, "提示",
                                      "选中的项目没有可用离线包：\n" + "\n".join("• " + n for n in no_pkg[:10]))
              return
          if no_pkg:
              self.append_log("提示: %d 项无离线包，已跳过: %s" % (len(no_pkg), ", ".join(no_pkg[:6])))
          lines = ["将使用离线包修复以下 %d 项：" % len(todo), ""]
          for pkg in todo.values():
              if pkg.get("font"):
                  lines.append("• 字体: " + pkg["name"])
              else:
                  lines.append("• %s%s" % (pkg["name"], "" if package_ready(pkg) else "  [包文件缺失]"))
          lines += ["", "部分组件完成后需重启。是否继续？"]
          if QMessageBox.question(self, "确认修复", "\n".join(lines),
                                  QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
              return
          ok = fail = skipped = 0
          failed_names = []
          for pid, pkg in todo.items():
              good = install_fonts_group(pid, self.append_log) if pkg.get("font") else install_package(pkg, self.append_log)
              if good == "skip":
                  skipped += 1
              elif good:
                  ok += 1
              else:
                  fail += 1
                  failed_names.append(pkg.get("name", pid))
          self.heroTitle.setText("修复完成")
          self.heroStat.setText("共处理 %d 项　成功 %d　失败 %d　跳过 %d" % (len(todo), ok, fail, skipped))
          self.heroIcon.setText("✓" if fail == 0 else "!")
          self.fix_done = True
          self.update_action_btn()
          self.append_log("修复结束: 成功 %d，失败 %d，跳过 %d。" % (ok, fail, skipped))
          self.status.showMessage("修复结束: 成功 %d，失败 %d，跳过 %d" % (ok, fail, skipped))
          if fail:
              QMessageBox.warning(self, "部分项目未修复",
                                  "以下 %d 项修复失败，请查看日志了解原因：\n\n%s\n\n"
                                  "常见原因：需要管理员权限、系统缺少安装源、或组件已由系统管理。" %
                                  (fail, "\n".join("• " + n for n in failed_names[:12])))
          # 自动重新检测，刷新列表与徽章，让用户看到修复后的真实状态
          self.append_log("自动重新检测以确认修复结果...")
          self.do_scan()

      def open_pkg(self):
          if not os.path.isdir(PKG_DIR):
              os.makedirs(PKG_DIR, exist_ok=True)
          os.startfile(PKG_DIR)


def main():
    if "--selftest" in sys.argv:
        results = run_scan()
        print(json.dumps(results, ensure_ascii=False, indent=1))
        return 0
    if not GUI_OK:
        print("错误: 缺少 PySide6/PyQt5 图形界面库。", file=sys.stderr)
        return 2
    app = QApplication(sys.argv)
    app.setFont(QFont("Microsoft YaHei", 9))
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
