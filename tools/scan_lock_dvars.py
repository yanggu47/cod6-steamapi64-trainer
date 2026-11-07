# -*- coding: utf-8 -*-
"""扫描模块中 lock/javelin/missile 相关 dvar 名字, 反查 dvar_t 并打印当前值 vs 默认值。"""
import struct, re, sys
import psutil
from pymem import Pymem
import pymem.process as pp

TARGET = "iw4sp.exe"
pid = next((p.pid for p in psutil.process_iter(["name"])
            if p.info["name"] and p.info["name"].lower() == TARGET), None)
if not pid:
    print("not running"); sys.exit(1)

pm = Pymem(int(pid))
mod = next(m for m in pp.enum_process_module(pm.process_handle) if m.name.lower() == TARGET.lower())
base, size = mod.lpBaseOfDll, mod.SizeOfImage
print(f"base={hex(base)} size={hex(size)}")

def read(addr, ln):
    try:
        return pm.read_bytes(addr, ln)
    except Exception:
        return None

# 感兴趣的 dvar 名字模式
PAT = re.compile(rb"[\x20-\x7e]{4,40}")
KEYWORDS = (b"lock", b"javelin", b"missile", b"rocket", b"lockon", b"target")

# 分块扫描整个模块找名字字符串
hits = {}
CHUNK = 0x100000
seen = set()
for off in range(0, size, CHUNK):
    buf = read(base + off, min(CHUNK + 64, size - off))
    if not buf:
        continue
    for m in PAT.finditer(buf):
        s = m.group()
        low = s.lower()
        if any(k in low for k in KEYWORDS):
            addr = base + off + m.start()
            if addr in seen:
                continue
            seen.add(addr)
            try:
                name = s.decode("ascii")
            except Exception:
                continue
            hits[addr] = name

print(f"found {len(hits)} candidate strings")
# 反查: 这些地址是否被 .data 段的 dvar_t+0x00 指针引用
# 简化: 直接在 .data 区段扫描 8 字节指针等于这些地址
DATA_START, DATA_END = base + 0x1A00000, base + 0x1B20000   # 修改器 dvar 指针区 (0x1AC.../0x1AD.../0x1ADE... 均落此范围)
ptrs = {}
for off in range(DATA_START, DATA_END, 8):
    d = read(off, 8)
    if not d:
        continue
    v = struct.unpack("<Q", d)[0]
    if v in hits:
        ptrs[off] = v

print("=" * 70)
for daddr, naddr in sorted(ptrs.items()):
    name = hits[naddr]
    cur = read(daddr + 0x10, 4)
    latch = read(daddr + 0x20, 4)
    cv = struct.unpack("<i", cur)[0] if cur else None
    lv = struct.unpack("<i", latch)[0] if latch else None
    print(f"dvar {name:32s} t={hex(daddr)} cur={cv} latch={lv}")
