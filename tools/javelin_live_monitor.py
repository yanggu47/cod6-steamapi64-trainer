# -*- coding: utf-8 -*-
"""标枪锁定实时监控: 检测到手持发射器类武器时, 持续打印武器状态机
(状态 / t1EC 倒计时 / t1F0 动画计时 / wid), 直到锁定成功或超时。"""
import struct, sys, time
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
base = mod.lpBaseOfDll
PS_RVA = 0x40CAE0
WDEF_RVA = 0x3EE320
NAMES = {0: "空闲", 1: "起举", 2: "起举2", 3: "起举3", 6: "开火/锁定进行", 8: "装填类",
         17: "换弹变体", 19: "换弹变体2", 20: "换弹变体3"}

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

def wname(idx):
    dp = struct.unpack("<Q", read(base + WDEF_RVA + idx * 8, 8))[0] if idx < 140 else 0
    if not dp or dp < 0x10000:
        return "?"
    try:
        raw = pm.read_bytes(dp - 64, 64)
        end = 64
        while end > 0 and raw[end - 1] == 0:
            end -= 1
        start = raw.rfind(b"\x00", 0, end)
        seg = raw[start + 1:end] if start >= 0 else raw[:end]
        s = seg.decode("ascii", "replace")
        return s if s.isprintable() and len(s) >= 2 else "?"
    except Exception:
        return "?"

print(f"attached pid={pid} base={hex(base)}", flush=True)
print("监控中... 请切出标枪并 ADS 瞄准目标 (Ctrl+C 停止)", flush=True)

active = False
last_line = ""
t0 = time.time()
while time.time() - t0 < 600:
    wid = u32(base + PS_RVA + 0x1E8)
    if wid is None:
        time.sleep(0.2); continue
    idx = wid & 0x1FF
    nm = wname(idx)
    is_launcher = idx in (9, 13, 63, 72, 73, 74, 85)
    if is_launcher:
        if not active:
            print(f"\n>>> 手持发射器 [{idx}] {nm}", flush=True)
            active = True
        parts = []
        for slot in range(2):
            sb = base + PS_RVA + 0x1E8 + slot * 0x1C
            st = i32(sb + 0x10)
            t1ec = i32(sb + 0x04)
            t1f0 = i32(sb + 0x08)
            w2 = u32(sb)
            label = NAMES.get(st, str(st))
            parts.append(f"s{slot}:wid={w2 & 0x1FF if w2 is not None else '?'},st={st}({label}),t1EC={t1ec},t1F0={t1f0}")
        line = " | ".join(parts)
        if line != last_line:
            print(time.strftime("%H:%M:%S"), line, flush=True)
            last_line = line
    else:
        if active:
            print(f"\n--- 切走: [{idx}] {nm}", flush=True)
            active = False
            last_line = ""
    time.sleep(0.1)
print("监控结束", flush=True)
