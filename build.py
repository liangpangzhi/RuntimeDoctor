# -*- coding: utf-8 -*-
"""构建单文件 exe（带管理员权限清单 + 自定义图标）"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
EXE = "RuntimeDoctor.exe"
ICON = os.path.join(ROOT, "app_icon.ico")
PNG = os.path.join(ROOT, "app_icon.png")
VERSION = os.path.join(ROOT, "version_info.txt")

cmd = [
    sys.executable, "-m", "PyInstaller",
    "--noconfirm", "--clean", "--onefile", "--windowed",
    "--uac-admin",
    "--name", "RuntimeDoctor",
    # exe 文件图标（任务栏 / 资源管理器）
    "--icon", ICON,
    # PE 版本资源（作者/版本号等，右键属性可见）
    "--version-file", VERSION,
    # 窗口图标 PNG 打包进 exe（运行时从 _MEIPASS 读取）
    "--add-data", PNG + os.pathsep + ".",
    "--distpath", os.path.join(ROOT, "dist"),
    "--workpath", os.path.join(ROOT, "build"),
    "--specpath", os.path.join(ROOT, "build"),
    os.path.join(ROOT, "app.py"),
]
print("Building:", " ".join(cmd), flush=True)
subprocess.check_call(cmd, cwd=ROOT)
src = os.path.join(ROOT, "dist", EXE)
dst = os.path.join(ROOT, EXE)
import shutil
# 直接覆盖，不先删除（避免部分环境的安全删除机制拦截）
shutil.copyfile(src, dst)
print("OK ->", dst, os.path.getsize(dst), "bytes")
