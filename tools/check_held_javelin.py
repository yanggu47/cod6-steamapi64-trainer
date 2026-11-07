# -*- coding: utf-8 -*-
"""读取当前手持武器 (槽0 wid) -> 武器表 def -> name/class/fireType/FX，排查标枪不锁定。
注意: PS_MIRRORS 是模块内静态镜像(数据直接在 base+rva), 非64位指针; 武器表 def 指针为8字节。"""
import struct, sys
import psutil
from pymem import Pymem

TARGET = "iw4sp.exe"

def find_pid():
    for p in psutil.process_iter(["name", "pid"]):
        try:
            if p.info["name"] and p.info["name"].lower() == TARGET:
                return p.info["pid"]
        except Exception:
            pass
    return None

pid = find_pid()
if not pid:
    print("iw4sp.exe not running")
    sys.exit(1)

pm = Pymem(int(pid))
import pymem.process as _pp
mod = next(m for m in _pp.enum_process_module(pm.process_handle) if m.name.lower() == TARGET.lower())
base = mod.lpBaseOfDll
print(f"attached pid={pid} base={hex(base)}")

PS_MIRRORS = [0x40CAE0, 0x417784, 0x422440, 0x535D38, 0xEEE070]
WDEF_RVA = 0x3EE320
MAXW = 140

def read(addr, ln):
    try:
        return pm.read_bytes(addr, ln)
    except Exception:
        return None

def u32(addr):
    d = read(addr, 4)
    return struct.unpack("<I", d)[0] if d else None

def i32(addr):
    d = read(addr, 4)
    return struct.unpack("<i", d)[0] if d else None

def u64(addr):
    d = read(addr, 8)
    return struct.unpack("<Q", d)[0] if d else None

def cstr(addr, maxlen=48):
    try:
        raw = pm.read_bytes(addr, maxlen)
        z = raw.find(b"\x00")
        if z >= 0:
            raw = raw[:z]
        return raw.decode("ascii", "replace")
    except Exception:
        return "?"

def wname(dp):
    """名字紧贴 def 前面 (def-0x9 起倒着找): 读 def 前 64 字节, 取最后一段可打印字符串"""
    try:
        raw = pm.read_bytes(dp - 64, 64)
        # 从末尾(def前)往回找: 跳过结尾的 NUL, 再往前找上一个 NUL
        end = 64
        while end > 0 and raw[end - 1] == 0:
            end -= 1
        start = raw.rfind(b"\x00", 0, end)
        seg = raw[start + 1:end] if start >= 0 else raw[:end]
        s = seg.decode("ascii", "replace")
        if s.isprintable() and len(s) >= 2:
            return s
        return "?"
    except Exception:
        return "?"

# 全部 4 个武器槽 (stride 0x1C, +0x1E8 起)
held_idx = None
for rva in PS_MIRRORS[:1]:
    for slot in range(4):
        wid = u32(base + rva + 0x1E8 + slot * 0x1C)
        st = u32(base + rva + 0x1E8 + slot * 0x1C + 0x10)
        print(f"slot{slot}: wid={hex(wid) if wid is not None else None} state={st}")
        if slot == 0 and wid is not None:
            held_idx = wid & 0x1FF

if held_idx is None:
    print("cannot read wid")
    sys.exit(1)
print(f"held weapon index = {held_idx}")

def wdef(idx):
    dp = u64(base + WDEF_RVA + idx * 8)
    if not dp or dp < 0x10000:
        return None
    return dp, wname(dp)

def winfo(idx):
    r = wdef(idx)
    if not r:
        return None
    dp, name = r
    return dict(idx=idx, dp=dp, name=name,
                cls=i32(dp + 0x50), ft=i32(dp + 0x64),
                fx1=u64(dp + 0x70), fx2=u64(dp + 0x78))

h = winfo(held_idx)
if h:
    print("=" * 64)
    print(f"HELD: [{h['idx']}] {h['name']!r} class={h['cls']} fireType={h['ft']} "
          f"FX1={hex(h['fx1']) if h['fx1'] else 0} FX2={hex(h['fx2']) if h['fx2'] else 0}")
else:
    print(f"held idx {held_idx} has no valid def")

print("=" * 64)
print("all launcher-class (7) weapons:")
for i in range(MAXW):
    w = winfo(i)
    if w and w["cls"] == 7:
        mark = "  <== HELD" if i == held_idx else ""
        print(f"  [{i:3d}] {w['name']:28s} fireType={w['ft']} FX1={hex(w['fx1']) if w['fx1'] else 0} "
              f"FX2={hex(w['fx2']) if w['fx2'] else 0}{mark}")

# 也打印所有 FX 被置空(=0)的武器，对照枪口焰残留
print("=" * 64)
print("weapons with FX1/FX2 == 0 (possible muzzle-flash blanked residue):")
for i in range(MAXW):
    w = winfo(i)
    if w and (w["fx1"] == 0 or w["fx2"] == 0) and w["name"] and w["name"].isprintable():
        print(f"  [{i:3d}] {w['name']:28s} class={w['cls']} fireType={w['ft']}")
