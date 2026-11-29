# -*- coding: utf-8 -*-
"""把 G:\字体 库补充进 RuntimePackages/Fonts 离线字体库，并重建 fonts.xml。

- 按来源文件夹归类字体组（gongwen/shouxie/pixian/riyu/english/guanggao）
- 用 PIL 读取字体内部 family 名生成注册表登记名 regname
- 复制时按内容(SHA1)去重；文件名冲突时加文件夹前缀
"""
import os, sys, glob, hashlib, shutil
import xml.etree.ElementTree as ET
import xml.sax.saxutils as sx

SRC_ROOT = r"G:\字体"
PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "RuntimePackages")
FONTS_DIR = os.path.join(PKG, "Fonts")
FONTS_XML = os.path.join(PKG, "fonts.xml")

# 文件夹名 -> 字体组
FOLDER_GROUP = {
    "A公文常用字体": "gongwen", "常用公文字体": "gongwen", "行政机关办公常用字体": "gongwen",
    "华文字体4款": "gongwen", "全字库3款": "gongwen", "台湾教育部标准字体3款": "gongwen",
    "方正字体": "gongwen", "一点明体": "gongwen", "刻石录字体3款": "gongwen",
    "书体坊字体8款": "gongwen",
    "手写字体": "shouxie", "清松手写体": "shouxie", "正风毛笔字体": "shouxie",
    "鸿雷板书简体": "shouxie", "黄煜臣江西拙楷": "shouxie", "贤二体": "shouxie",
    "Unifont点阵黑": "pixian", "中文像素字体": "pixian", "点点像素": "pixian",
    "松邦 12款日文字体": "riyu",
    "英文可商用字体75款": "english",
}
# 根目录散文件的归类
ROOT_FILE_GROUP = {
    "台湾明体.TTF": "gongwen", "安卓标准中文字体.TTF": "gongwen", "文鼎PL细上海宋.TTF": "gongwen",
    "PhonepadTwo.ttf": "english",
}
DEFAULT_GROUP = "guanggao"  # 其余归广告/设计/通用

FONT_EXTS = (".ttf", ".otf", ".ttc", ".fon")


def sha1(path, _c={}):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def font_family(path):
    """读取字体内部 family 名；失败返回 None。"""
    try:
        from PIL import ImageFont
        f = ImageFont.truetype(path, 12, index=0)
        fam, style = f.getname()
        fam = (fam or "").strip()
        return fam or None
    except Exception:
        return None


def main():
    # 1) 读取现有 fonts.xml（保留原 27 款定义与文件）
    old_entries = []
    if os.path.isfile(FONTS_XML):
        for node in ET.parse(FONTS_XML).getroot().findall("font"):
            a = node.attrib
            if a.get("file"):
                old_entries.append({k: a.get(k, "") for k in ("file", "regname", "display", "group")})
    old_files = {e["file"] for e in old_entries}
    old_hashes = {}
    for e in old_entries:
        p = os.path.join(FONTS_DIR, e["file"])
        if os.path.isfile(p):
            try:
                old_hashes[e["file"]] = sha1(p)
            except Exception:
                pass
    print("现有字体定义: %d 款" % len(old_entries))

    # 2) 收集 G:\字体 全部字体文件 -> (路径, 组)
    items = []  # (src_path, group, folder_name)
    for name in os.listdir(SRC_ROOT):
        full = os.path.join(SRC_ROOT, name)
        if os.path.isdir(full):
            g = FOLDER_GROUP.get(name, DEFAULT_GROUP)
            for f in glob.glob(os.path.join(full, "**", "*"), recursive=True):
                if os.path.isfile(f) and f.lower().endswith(FONT_EXTS):
                    items.append((f, g, name))
        elif name.lower().endswith(FONT_EXTS):
            items.append((full, ROOT_FILE_GROUP.get(name, DEFAULT_GROUP), ""))
    print("收集到字体文件: %d 个" % len(items))

    # 3) 复制 + 去重 + 生成条目
    os.makedirs(FONTS_DIR, exist_ok=True)
    used_names = set(old_files)
    used_hashes = set(old_hashes.values())
    new_entries = []
    skip_dup = skip_hash = fail = 0
    for i, (src, group, folder) in enumerate(items, 1):
        try:
            h = sha1(src)
        except Exception as exc:
            print("  [跳过] 读文件失败 %s: %s" % (src, exc))
            fail += 1
            continue
        if h in used_hashes:
            skip_hash += 1
            continue
        base = os.path.basename(src)
        stem, ext = os.path.splitext(base)
        target = base
        if target.lower() in used_names or os.path.isfile(os.path.join(FONTS_DIR, target)):
            # 同名不同内容：加文件夹前缀
            slug = "".join(ch for ch in folder if ch.isalnum() or ch in "ABCDEF" or ord(ch) > 127)[:10] or "dup"
            target = "%s_%s%s" % (stem, slug, ext)
            n = 1
            while target.lower() in used_names or os.path.isfile(os.path.join(FONTS_DIR, target)):
                target = "%s_%s_%d%s" % (stem, slug, n, ext)
                n += 1
        try:
            shutil.copy2(src, os.path.join(FONTS_DIR, target))
        except Exception as exc:
            print("  [失败] 复制 %s: %s" % (src, exc))
            fail += 1
            continue
        used_names.add(target.lower())
        used_hashes.add(h)
        fam = font_family(src) or stem
        regname = "%s (%s)" % (fam, "OpenType" if ext.lower() == ".otf" else "TrueType")
        new_entries.append({
            "file": target, "regname": regname,
            "display": stem, "group": group,
        })
        if i % 60 == 0:
            print("  进度 %d/%d" % (i, len(items)))

    all_entries = old_entries + new_entries
    # 4) 写 fonts.xml（UTF-8 无 BOM，带注释头）
    bak = FONTS_XML + ".bak"
    if os.path.isfile(FONTS_XML):
        shutil.copy2(FONTS_XML, bak)
    lines = ['<?xml version="1.0" encoding="utf-8"?>',
             '<!-- 离线字体清单: file=文件(Fonts/下) regname=注册表登记名 display=显示名 group=分组 -->',
             '<fonts>']

    def esc(s):
        return (str(s).replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace('"', "&quot;"))

    for e in all_entries:
        lines.append('  <font file="%s" regname="%s" display="%s" group="%s" />' % (
            esc(e["file"]), esc(e["regname"]), esc(e["display"]), e["group"]))
    lines.append('</fonts>')
    with open(FONTS_XML, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    # 5) 汇总
    from collections import Counter
    cnt = Counter(e["group"] for e in all_entries)
    size = sum(os.path.getsize(os.path.join(FONTS_DIR, e["file"])) for e in all_entries
               if os.path.isfile(os.path.join(FONTS_DIR, e["file"])))
    print()
    print("=== 完成 ===")
    print("新增: %d 款 | 内容重复跳过: %d | 失败: %d" % (len(new_entries), skip_hash, fail))
    print("清单总计: %d 款 | 分组: %s" % (len(all_entries), dict(cnt)))
    print("Fonts 目录总体量: %.2f GB" % (size / 1024 / 1024 / 1024))
    # 校验每个条目的文件都存在
    miss = [e["file"] for e in all_entries if not os.path.isfile(os.path.join(FONTS_DIR, e["file"]))]
    print("清单文件缺失: %d" % len(miss))


if __name__ == "__main__":
    main()
