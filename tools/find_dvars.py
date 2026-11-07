# -*- coding: utf-8 -*-
"""find_dvars.py — 在 iw4sp.exe 模块内定位 dvar 结构
思路: 搜 dvar 名字字符串(.rdata) -> 反查指向字符串的 8 字节指针(.data, 即 dvar_t.name)
     -> 转储 dvar_t 附近内容, 识别数值字段
"""
import re, struct, ctypes
import pymem, pymem.process, psutil

pid = next(p.info["pid"] for p in psutil.process_iter(["name", "pid"])
           if (p.info["name"] or "").lower() == "iw4sp.exe")
pm = pymem.Pymem(pid); h = pm.process_handle
mod = next(m for m in pymem.process.enum_process_module(pm.process_handle)
           if m.name.lower() == "iw4sp.exe")
base, size = mod.lpBaseOfDll, mod.SizeOfImage
print(f"模块基址 {base:#x} 大小 {size:#x}")

buf = ctypes.create_string_buffer(size)
got = ctypes.c_size_t()
ctypes.windll.kernel32.ReadProcessMemory(h, ctypes.c_void_p(base), buf, size, ctypes.byref(got))
img = buf.raw[:got.value]
print(f"读入 {len(img)} 字节")

def find_str(pat: bytes):
    """返回 [(字符串, VA)]"""
    out = []
    for m in re.finditer(re.escape(pat) + b"\x00", img):
        out.append(m.start())
    return out

def find_ptr(va):
    """在模块内找指向 va 的 8 字节指针"""
    needle = struct.pack("<Q", base + va)
    out = []
    i = img.find(needle)
    while i != -1:
        out.append(i)
        i = img.find(needle, i + 1)
    return out

def dump_dvar(name_off, label):
    va = name_off
    ptrs = find_ptr(va)
    print(f"\n=== {label}: 字符串 @模块+{va:X} ({img[name_off:name_off+40].split(b'\x00')[0].decode(errors='ignore')}) ===")
    for p in ptrs[:5]:
        blk = img[p:p + 0x40]
        ints = [struct.unpack_from("<i", blk, o)[0] for o in range(0, 0x40, 4)]
        print(f"  dvar_t @模块+{p:X}:")
        print(f"    int32 视图: {ints}")
        flts = [round(struct.unpack_from("<f", blk, o)[0], 3) for o in range(0, 0x40, 4)]
        print(f"    float视图: {flts}")

# 1) 已知名字
for name, label in [(b"g_speed", "g_speed 移动速度"),
                    (b"laserForceOn", "laserForceOn 激光"),
                    (b"cg_fov", "cg_fov 视野")]:
    hits = find_str(name)
    for hh in hits[:2]:
        dump_dvar(hh, label)

# 2) 爆炸子弹: 搜含 xplosive 的所有字符串
print("\n=== 搜索含 'xplosive' 的字符串 ===")
names = set()
for m in re.finditer(rb"[\x20-\x7e]{4,60}", img):
    s = m.group()
    if b"xplosive" in s.lower() or b"Explosive" in s:
        names.add(m.start())
for off in sorted(names)[:20]:
    s = img[off:off + 60].split(b"\x00")[0].decode(errors="ignore")
    print(f"  模块+{off:X}: {s}")
for off in sorted(names)[:6]:
    dump_dvar(off, "explosive候选")
