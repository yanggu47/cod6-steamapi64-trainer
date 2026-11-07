# -*- coding: utf-8 -*-
"""
MW2 (2009) Steam 64-bit 战役修改器 v2.6
半透明悬浮菜单 (无边框, Home 显示/隐藏, 拖标题移动, ✕ 退出并还原全部效果)
单实例互斥: 重复启动直接拒绝 (多实例会互相干扰开关状态)
功能 (菜单与热键同序, 全部切换即时生效):
      F1 无敌 | F2 无限弹药(免换弹,含双持左手) | F3 快速开火 | F4 全自动
      F5 无后坐力 | F6 无散布 | F7 爆炸子弹 | F8 激光瞄准 | F9 加速移动
      F10 无枪口火焰 | F11 无烟雾
仅限单人战役 (iw4sp.exe)。检测到多人模式拒绝工作。
"""
import sys, os, json, time, struct, ctypes, threading
import tkinter as tk
from tkinter import ttk, messagebox
import pymem, pymem.process, psutil

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(HERE, "trainer_config.json")

# ---------------- 地址配置 (模块相对偏移, 来自逆向验证, 见 FINDINGS.md) ----------------
HEALTH_RVAS  = [0x40CC2C, 0x4178D0, 0x42258C, 0x535E84, 0xD9E1D4, 0xEEE1BC]
# 弹药/投掷物: 每组镜像的槽位 (全部差分验证):
#   每槽 0xC 字节含两个计数: 武器1(+0x00,+0x04) 武器2(+0x0C,+0x10) 手雷(+0x18) 闪光(+0x24)
#   +0x28 = 双持(akimbo)武器的左手弹药 (ps+0x37C 实测: 左枪打空卡换弹, 换弹后 0->2)
_AMMO_MIRRORS = [0x40CE34, 0x417AD8, 0x422794, 0x53608C, 0xEEE3C4]
AMMO_RVAS    = [a + off for a in _AMMO_MIRRORS for off in (0x00, 0x04, 0x0C, 0x10, 0x18, 0x24, 0x28)]
AMMO_VALUE   = 60          # 锁定的数量值
HEALTH_VALUE = 100

# playerState 静态镜像 (ps = 弹药镜像 - 0x354):
#   +0x2C4 = 弹道层 viewKick (开枪累加后衰减, 快速开火时导致视角/弹着点漂移回落)
#   +0x2CC = 散布覆盖值, +0x2D0 = 覆盖开关 (==2 时引擎直接用 +0x2CC 作散布, 即原生 setspreadoverride)
PS_MIRRORS = [a - 0x354 for a in _AMMO_MIRRORS]
PS_OFF_KICK    = 0x2C4
PS_OFF_SPREAD  = 0x2CC
PS_OFF_SPREADF = 0x2D0

# 快速开火: 开火间隔加载指令 mov eax,[r15+0x3C] -> xor eax,eax; inc eax (间隔 1ms)
# 见 FINDINGS.md: ps+0x1EC = 每发间隔计时器, 实时观测验证
RF_RVA   = 0x83B73
RF_ORIG  = b"\x41\x8b\x47\x3c"
RF_PATCH = b"\x31\xc0\xff\xc0"

# dvar 表: 引擎调试变量, dvar_t+0x00=name指针(启动时校验), +0x10=当前值
# (find_dvars.py 定位, 名字指针交叉验证)
DVARS = {
    # key: (rva, 启用值, 默认值, 写入类型, 名字)
    "explosive": (0x1ADA2C0, 1, 0, "int",   "bg_forceExplosiveBullets"),
    "laser":     (0x1AD8220, 1, 0, "int",   "laserForceOn"),
    "nrx_scale": (0x1AD9000, 0.0, 0.8, "float", "bg_viewKickScale"),
    "nrx_min":   (0x1AD90C0, 0.0, 5.0, "float", "bg_viewKickMin"),
    "nrx_rand":  (0x1AD9120, 0.0, 0.4, "float", "bg_viewKickRandom"),
    "speed":     (0x1ADE700, 350, 190, "int",   "g_speed"),
    "nosmoke":   (0x1ACE680, 0, 1, "int",   "fx_drawClouds"),   # 云雾类特效: 枪口烟/爆炸烟
    # rva=0 = 纯动态定位 (靠 _resolve_dvars 运行时查找); 命中血雾(cg_blood)保留不动
    "nb_overlay":(0,         0, 0.3, "float", "hud_bloodOverlayLerpRate"),  # 受伤屏幕血污渐入速率
}
DVAR_BOOL_KEYS = ("explosive", "laser", "nosmoke")

# 无枪口火焰: 武器定义表 +0x3EE320 ([表+武器id*8] = def 指针)
# def+0x70 = viewFlashEffect (第一人称枪口焰), def+0x78 = worldFlashEffect (世界枪口焰/火光)
# 置空后引擎跳过播放, 其他特效(命中/爆炸/音效)全部保留
WEAPONDEF_TBL_RVA = 0x3EE320
MUZZLE_FX_OFFS    = (0x70, 0x78)

# 全自动: def+0x64 = fireType (10 把已知武器差分验证)
#   0=FULLAUTO, 1=SINGLESHOT/半自动, 2=双连发, 3=三连发(m16), 4=四连发, 5=双管齐射(ranger实测)
# 实测全表只有 {0,1,3,5}, 补丁集取 1~5
# 武器表实际约 139 槽 (80+ 是双持/附件变体, 首版只扫 80 漏了 akimbo ranger!)
WEAPON_TBL_SLOTS = 140
FIRETYPE_OFF  = 0x64
FIRETYPE_AUTO = 0
FIRETYPE_PATCH = (1, 2, 3, 4, 5)

def load_cfg():
    if os.path.exists(CFG):
        try:
            return json.load(open(CFG))
        except Exception:
            pass
    return {}

def save_cfg(cfg):
    json.dump(cfg, open(CFG, "w"))

class Trainer:
    def __init__(self, log):
        self.log = log
        self.pm = None
        self.base = 0
        self.pid = 0
        self.running = True
        self.features = {"god": False, "ammo": False, "rapid": False,
                         "explosive": False, "laser": False, "norecoil": False, "speed": False,
                         "nosmoke": False, "muzzle": False, "nospread": False, "fullauto": False}
        self._muzzle_backup = {}     # def指针 -> (原0x70, 原0x78)
        self._muzzle_last = 0.0
        self._spread_backup = {}     # ps镜像rva -> (原0x2CC, 原0x2D0)
        self._fullauto_backup = {}   # def指针 -> 原fireType(int32)
        self._fullauto_last = 0.0
        self._overlay_backup = None  # 血污 overlay 原始值 (开启时捕获)
        self._persist_file = os.path.join(HERE, "trainer_backups.json")
        self.speed_value = 350   # 加速移动目标速度 (GUI Spinbox 同步)
        self._dvar_va = {}        # key -> dvar 值绝对地址 (动态解析缓存)
        self._dvar_resolved = False  # 本轮附加是否已做过全模块扫描
        self._mod_size = 0        # 模块 SizeOfImage (扫描范围)

    # ---------- 进程管理 ----------
    def find_game(self):
        """返回 True 如果附加成功; 仅单人 iw4sp.exe"""
        for p in psutil.process_iter(["name", "pid"]):
            n = (p.info["name"] or "").lower()
            if n == "iw4mp.exe":
                self.log("⛔ 检测到多人模式 (iw4mp.exe) — 本修改器仅限单人战役, 拒绝工作!", "red")
                return False
            if n == "iw4sp.exe":
                if self.pid == p.info["pid"]:
                    return True
                try:
                    self.pm = pymem.Pymem(p.info["pid"])
                    mod = next(m for m in pymem.process.enum_process_module(self.pm.process_handle)
                               if m.name.lower() == "iw4sp.exe")
                    self.base = mod.lpBaseOfDll
                    self._mod_size = mod.SizeOfImage
                    self.pid = p.info["pid"]
                    self._dvar_va.clear()      # 新会话 dvar 布局可能变化, 强制重新定位
                    self._dvar_resolved = False
                    self._persist_adopt()      # 上次进程被杀的残留备份, 重新纳管
                    self.log(f"✅ 已附加 iw4sp.exe (PID {self.pid})", "green")
                    return True
                except Exception as e:
                    self.log(f"[-] 附加失败: {e}", "red")
                    return False
        return False

    def detach(self):
        self.pm, self.base, self.pid = None, 0, 0
        self.log("[-] 与游戏断开 (游戏退出?)", "orange")

    def read(self, addr, size):
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t()
        if ctypes.windll.kernel32.ReadProcessMemory(self.pm.process_handle, ctypes.c_void_p(addr),
                                                    buf, size, ctypes.byref(got)) and got.value == size:
            return buf.raw
        return None

    def write(self, addr, data):
        got = ctypes.c_size_t()
        return bool(ctypes.windll.kernel32.WriteProcessMemory(self.pm.process_handle,
                                                              ctypes.c_void_p(addr), data, len(data), ctypes.byref(got)))

    def validate_offsets(self):
        """校验偏移是否还有效: 血量镜像应为 0..1000 的 int"""
        for rva in HEALTH_RVAS[:2]:
            d = self.read(self.base + rva, 4)
            if d is None:
                return False
            v = struct.unpack("<i", d)[0]
            if not (0 <= v <= 1000):
                return False
        return True

    # ---------- 快速开火 (代码补丁, 字节校验+幂等) ----------
    def rapid_ensure(self, want_on):
        """want_on=True 确保补丁已应用; False 确保还原。返回实际状态或 None(未连接/字节不符)"""
        if not (self.pm and self.base):
            return None
        addr = self.base + RF_RVA
        cur = self.read(addr, 4)
        if cur is None:
            return None
        if want_on and cur == RF_ORIG:
            old = ctypes.c_ulong()
            ctypes.windll.kernel32.VirtualProtectEx(self.pm.process_handle, ctypes.c_void_p(addr),
                                                    4, 0x40, ctypes.byref(old))
            if self.write(addr, RF_PATCH):
                return True
        elif not want_on and cur == RF_PATCH:
            old = ctypes.c_ulong()
            ctypes.windll.kernel32.VirtualProtectEx(self.pm.process_handle, ctypes.c_void_p(addr),
                                                    4, 0x40, ctypes.byref(old))
            if self.write(addr, RF_ORIG):
                return False
        elif want_on and cur == RF_PATCH:
            return True   # 已是补丁状态
        elif not want_on:
            return False  # 已是原始状态
        return None       # 字节不符 (游戏更新?)

    # ---------- dvar 功能 ----------
    # dvar 注册顺序在游戏每次重启间可能变化 (实测 dvar 池整体位移), 硬编码地址只做快速路径,
    # 名字校验失败时自动全模块扫描重新定位 (搜名字字符串 -> 反查指针 -> dvar_t+0x10=值)
    def _dvar_addr(self, key):
        """返回 dvar 值的绝对地址; 失败返回 None"""
        if key in self._dvar_va:
            return self._dvar_va[key]
        if not (self.pm and self.base):
            return None
        rva, _, _, _, name = DVARS[key]
        # 快速路径: 硬编码 RVA + 名字指针校验 (rva=0 = 纯动态)
        if rva:
            try:
                ptr = struct.unpack("<Q", self.read(self.base + rva - 0x10, 8))[0]
                s = self.read(ptr, len(name) + 1)
                if s and s.decode(errors="ignore").rstrip("\x00") == name:
                    addr = self.base + rva
                    self._dvar_va[key] = addr
                    return addr
            except Exception:
                pass
        # 慢速路径: 动态定位 (一次性, 之后走缓存)
        self._resolve_dvars()
        return self._dvar_va.get(key)

    def _resolve_dvars(self):
        """全模块扫描定位所有 dvar (约 0.6s, 每次附加最多一次)"""
        if self._dvar_resolved or not (self.pm and self.base) or not self._mod_size:
            return
        self._dvar_resolved = True
        self.log("[*] dvar 偏移已变化, 正在动态重新定位 (~0.6秒)...")
        size = self._mod_size
        CH = 0x200000
        # pass1: 定位名字字符串
        str_va = {}
        for start in range(0, size, CH):
            data = self.read(self.base + start, min(CH, size - start))
            if not data:
                continue
            for k in DVARS:
                if k in str_va:
                    continue
                nm = DVARS[k][4].encode() + b"\x00"
                i = data.find(nm)
                while i >= 0:
                    if i == 0 or data[i - 1] == 0:   # 前导也是 0 = 完整字符串
                        str_va[k] = self.base + start + i
                        break
                    i = data.find(nm, i + 1)
            if len(str_va) == len(DVARS):
                break
        # pass2: 反查指针 -> dvar_t; 值==默认值 的候选优先
        best, fb = {}, {}
        for start in range(0, size, CH):
            data = self.read(self.base + start, min(CH, size - start))
            if not data:
                continue
            for k, sva in str_va.items():
                pb = struct.pack("<Q", sva)
                i = data.find(pb)
                while i >= 0:
                    cand = self.base + start + i      # dvar_t+0x00 = 名字指针
                    v = self.read(cand + 0x10, 4)     # dvar_t+0x10 = 当前值
                    if v:
                        fb.setdefault(k, cand + 0x10)
                        dft, typ = DVARS[k][2], DVARS[k][3]
                        try:
                            cur = struct.unpack("<f", v)[0] if typ == "float" else struct.unpack("<i", v)[0]
                            if abs(cur - dft) < (0.01 if typ == "float" else 1):
                                best[k] = cand + 0x10
                        except Exception:
                            pass
                    i = data.find(pb, i + 8)
        n = 0
        for k in DVARS:
            addr = best.get(k) or fb.get(k)
            if addr:
                self._dvar_va[k] = addr
                n += 1
        self.log(f"[*] dvar 动态定位完成: {n}/{len(DVARS)}", "gray" if n == len(DVARS) else "orange")

    def dvar_ok(self, key):
        return self._dvar_addr(key) is not None

    # ---------- F12 无屏幕血污 (只关受伤时的屏幕血污, 命中血雾保留) ----------
    def noblood_apply(self, on):
        """on: 血污overlay速率=0 (首次捕获原值); off: 恢复原值"""
        if on:
            if self._overlay_backup is None:
                addr = self._dvar_addr("nb_overlay")
                if addr:
                    v = self.read(addr, 4)
                    if v:
                        self._overlay_backup = v
            self.dvar_write("nb_overlay", struct.pack("<f", 0.0))
            return True
        else:
            ok = False
            if self._overlay_backup is not None:
                ok = self.dvar_write("nb_overlay", self._overlay_backup)
                self._overlay_backup = None
            return ok

    def dvar_write(self, key, data):
        """写 dvar 当前值; 未定位成功返回 False"""
        addr = self._dvar_addr(key)
        return bool(addr) and self.write(addr, data)

    def dvar_restore(self, keys):
        """关闭时一次性恢复默认值"""
        done = []
        for k in keys:
            dft, typ, name = DVARS[k][2], DVARS[k][3], DVARS[k][4]
            data = struct.pack("<f", dft) if typ == "float" else struct.pack("<i", int(dft))
            if self.dvar_write(k, data):
                done.append(name)
        if done:
            self.log(f"[-] 已恢复默认: {', '.join(done)}")

    # ---------- 备份持久化 (进程被杀后重启修改器可恢复残留) ----------
    def _persist_save(self):
        try:
            data = {
                "muzzle": {hex(k): [v[0].hex(), v[1].hex()] for k, v in self._muzzle_backup.items()},
                "fullauto": {hex(k): v.hex() for k, v in self._fullauto_backup.items()},
            }
            json.dump(data, open(self._persist_file, "w"))
        except Exception:
            pass

    def _persist_adopt(self):
        """采纳磁盘上的未还原备份: 仅当该武器当前确实处于补丁态"""
        try:
            data = json.load(open(self._persist_file))
        except Exception:
            return
        try:
            for k, (h70, h78) in data.get("muzzle", {}).items():
                ptr = int(k, 16)
                if ptr in self._muzzle_backup:
                    continue
                v70 = self.read(ptr + MUZZLE_FX_OFFS[0], 8)
                v78 = self.read(ptr + MUZZLE_FX_OFFS[1], 8)
                if v70 == b"\x00" * 8 or v78 == b"\x00" * 8:
                    self._muzzle_backup[ptr] = (bytes.fromhex(h70), bytes.fromhex(h78))
            for k, hv in data.get("fullauto", {}).items():
                ptr = int(k, 16)
                if ptr in self._fullauto_backup:
                    continue
                cur = self.read(ptr + FIRETYPE_OFF, 4)
                if cur == b"\x00\x00\x00\x00":
                    self._fullauto_backup[ptr] = bytes.fromhex(hv)
        except Exception:
            pass

    # ---------- 无枪口火焰 ----------
    def muzzle_ensure(self, on):
        """on=True: 遍历武器定义表, 备份并置空枪口焰 FX 指针 (每秒重扫一次, 覆盖换关卡);
        on=False: 全部恢复并清空备份"""
        if not (self.pm and self.base):
            return
        tbl = self.base + WEAPONDEF_TBL_RVA
        if on:
            for i in range(0, WEAPON_TBL_SLOTS):
                raw = self.read(tbl + i * 8, 8)
                if raw is None:
                    break
                ptr = struct.unpack("<Q", raw)[0]
                if not (0x100000000 < ptr < 0x7FFFFFFFFFFF):
                    continue
                if ptr not in self._muzzle_backup:
                    v70 = self.read(ptr + 0x70, 8)
                    v78 = self.read(ptr + 0x78, 8)
                    if v70 is None or v78 is None:
                        continue
                    self._muzzle_backup[ptr] = (v70, v78)
                for off in MUZZLE_FX_OFFS:
                    self.write(ptr + off, b"\x00" * 8)
        else:
            for ptr, (v70, v78) in list(self._muzzle_backup.items()):
                if 0x100000000 < ptr < 0x7FFFFFFFFFFF:
                    self.write(ptr + 0x70, v70)
                    self.write(ptr + 0x78, v78)
            self._muzzle_backup.clear()
        self._persist_save()

    # ---------- 全自动 (fireType -> FULLAUTO) ----------
    def fullauto_ensure(self, on):
        """on=True: 遍历武器定义表, 备份并把 fireType=1~4 改成 0 (每秒重扫, 覆盖换关卡);
        on=False: 全部恢复原值并清空备份"""
        if not (self.pm and self.base):
            return
        tbl = self.base + WEAPONDEF_TBL_RVA
        if on:
            for i in range(WEAPON_TBL_SLOTS):
                raw = self.read(tbl + i * 8, 8)
                if raw is None:
                    break
                ptr = struct.unpack("<Q", raw)[0]
                if not (0x100000000 < ptr < 0x7FFFFFFFFFFF):
                    continue
                if ptr not in self._fullauto_backup:
                    v = self.read(ptr + FIRETYPE_OFF, 4)
                    cls = self.read(ptr + 0x50, 4)   # def+0x50 = weaponClass
                    if v is None or cls is None:
                        continue
                    if struct.unpack("<i", cls)[0] in (7, 9, 12):
                        # 发射器/手雷/榴弹: 全自动会打断标枪锁定逻辑, 不改
                        self._fullauto_backup[ptr] = v
                        continue
                    self._fullauto_backup[ptr] = v
                orig = struct.unpack("<i", self._fullauto_backup[ptr])[0]
                if orig in FIRETYPE_PATCH:   # 单发/半自动/点射/双管 -> 全自动
                    self.write(ptr + FIRETYPE_OFF, struct.pack("<i", FIRETYPE_AUTO))
        else:
            for ptr, v in list(self._fullauto_backup.items()):
                if 0x100000000 < ptr < 0x7FFFFFFFFFFF:
                    self.write(ptr + FIRETYPE_OFF, v)
            self._fullauto_backup.clear()
        self._persist_save()

    # ---------- 无散布 (引擎原生覆盖机制: ps+0x2D0=2 时散布直接取 ps+0x2CC) ----------
    def nospread_ensure(self, on):
        """on=True: 备份并写入 5 个 ps 镜像 覆盖值=0/开关=2 (循环持续维持, 覆盖换关卡);
        on=False: 恢复备份原值"""
        if not (self.pm and self.base):
            return
        for rva in PS_MIRRORS:
            ps = self.base + rva
            if on:
                if rva not in self._spread_backup:
                    vcc = self.read(ps + PS_OFF_SPREAD, 4)
                    vd0 = self.read(ps + PS_OFF_SPREADF, 4)
                    if vcc is None or vd0 is None:
                        continue
                    self._spread_backup[rva] = (vcc, vd0)
                self.write(ps + PS_OFF_SPREAD, struct.pack("<i", 0))
                self.write(ps + PS_OFF_SPREADF, struct.pack("<i", 2))
            else:
                bk = self._spread_backup.get(rva)
                if bk:
                    self.write(ps + PS_OFF_SPREAD, bk[0])
                    self.write(ps + PS_OFF_SPREADF, bk[1])
        if not on:
            self._spread_backup.clear()

    # ---------- 退出时还原全部修改 ----------
    def restore_all(self):
        """关闭修改器: 代码补丁还原, dvar 恢复默认, 武器def/散布恢复备份。
        god/ammo 只需停止冻结 (数值停在当前值, 无需还原)。幂等可重复调用。"""
        if not (self.pm and self.base):
            return
        try:
            if self.features.get("rapid"):
                self.rapid_ensure(False)
            dk = [k for k in ("explosive", "laser", "nosmoke", "speed") if self.features.get(k)]
            if self.features.get("noblood"):
                self.noblood_apply(False)
            if self.features.get("norecoil"):
                dk += ["nrx_scale", "nrx_min", "nrx_rand"]
            if dk:
                self.dvar_restore(dk)
            if self.features.get("muzzle"):
                self.muzzle_ensure(False)
            if self.features.get("nospread"):
                self.nospread_ensure(False)
            if self.features.get("fullauto"):
                self.fullauto_ensure(False)
        except Exception:
            pass

    # ---------- 功能循环 (仅写模块静态区, 实测安全) ----------
    def loop_god_ammo(self):
        while self.running:
            try:
                if self.pm and self.base:
                    if self.features["god"]:
                        data = struct.pack("<i", HEALTH_VALUE)
                        for rva in HEALTH_RVAS:
                            self.write(self.base + rva, data)
                    if self.features["ammo"]:
                        data = struct.pack("<i", AMMO_VALUE)
                        for rva in AMMO_RVAS:
                            self.write(self.base + rva, data)
                    if self.features["explosive"]:
                        self.dvar_write("explosive", struct.pack("<i", 1))
                    if self.features["laser"]:
                        self.dvar_write("laser", struct.pack("<i", 1))
                    if self.features["nosmoke"]:
                        self.dvar_write("nosmoke", struct.pack("<i", 0))
                    if self.features["noblood"]:
                        self.noblood_apply(True)
                    if self.features["muzzle"] and time.time() - self._muzzle_last > 0.5:
                        self._muzzle_last = time.time()
                        self.muzzle_ensure(True)
                    if self.features["fullauto"] and time.time() - self._fullauto_last > 0.5:
                        self._fullauto_last = time.time()
                        self.fullauto_ensure(True)
                    if self.features["norecoil"]:
                        zd = struct.pack("<f", 0.0)
                        for k in ("nrx_scale", "nrx_min", "nrx_rand"):
                            self.dvar_write(k, zd)
                        # 弹道层 kick 冻结: 治快速开火时的视角/弹着点漂移回落
                        for rva in PS_MIRRORS:
                            self.write(self.base + rva + PS_OFF_KICK, struct.pack("<f", 0.0))
                    if self.features["nospread"]:
                        data_cc = struct.pack("<i", 0)
                        data_d0 = struct.pack("<i", 2)
                        for rva in PS_MIRRORS:
                            self.write(self.base + rva + PS_OFF_SPREAD, data_cc)
                            self.write(self.base + rva + PS_OFF_SPREADF, data_d0)
                    if self.features["speed"]:
                        self.dvar_write("speed", struct.pack("<i", int(self.speed_value)))
                    if self.features["rapid"]:
                        # 榴弹发射器/装填节拍加速: 状态8(榴弹装填动画)与状态2(榴弹节拍)
                        # 靠 t1EC 倒计时放行, 压到 1ms 即连续速射 (实测 GL t1EC=2549/650)
                        one = struct.pack("<i", 1)
                        for rva in PS_MIRRORS:
                            sb = self.base + rva + 0x1E8
                            for slot in range(4):
                                st = self.read(sb + slot * 0x1C + 0x10, 4)
                                if st and struct.unpack("<i", st)[0] in (2, 8):
                                    self.write(sb + slot * 0x1C + 0x04, one)
            except Exception:
                pass
            time.sleep(0.01)


# ---------------- GUI (半透明悬浮菜单) ----------------
# 菜单顺序与热键一致: F1~F11 依次对应下面每一行
ROWS = [
    ("god",       "无敌 (F1)",        "血量锁定100"),
    ("ammo",      "无限弹药 (F2)",    "免换弹, 含双持左手"),
    ("rapid",     "快速开火 (F3)",    "射击间隔1ms"),
    ("fullauto",  "全自动 (F4)",      "单发/半自动/点射→全自动"),
    ("norecoil",  "无后坐力 (F5)",    "连发不漂移"),
    ("nospread",  "无散布 (F6)",      "弹着点必中准星"),
    ("explosive", "爆炸子弹 (F7)",    "子弹全部变榴弹"),
    ("laser",     "激光瞄准 (F8)",    "所有武器强制激光"),
    ("speed",     "加速移动 (F9)",    "默认190, 建议250~500"),
    ("muzzle",    "无枪口火焰 (F10)", "只去枪口焰, 保留打击感"),
    ("nosmoke",   "无烟雾 (F11)",     "关枪口烟/爆炸烟"),
    ("noblood",   "无屏幕血污 (F12)", "受伤时屏幕不再糊血, 命中血雾保留"),
]
HOTKEYS = {0x70: "god", 0x71: "ammo", 0x72: "rapid", 0x73: "fullauto", 0x74: "norecoil",
           0x75: "nospread", 0x76: "explosive", 0x77: "laser", 0x78: "speed",
           0x79: "muzzle", 0x7A: "nosmoke", 0x7B: "noblood"}   # F1~F12, 顺序与菜单一致
VK_HOME = 0x24

class App:
    def __init__(self):
        self.tr = Trainer(self.log)
        self.win = tk.Tk()
        self.win.title("MW2 (steam64)战役修改器 v2.6")
        self.win.overrideredirect(True)          # 无边框悬浮
        self.win.attributes("-topmost", True)
        self.win.attributes("-alpha", 0.86)      # 半透明
        self.win.configure(bg="#14141c")
        self.win.geometry("+40+40")
        self._home_down = False
        self._drag = None
        self._build()
        self.win.protocol("WM_DELETE_WINDOW", self._on_close)
        threading.Thread(target=self.tr.loop_god_ammo, daemon=True).start()
        threading.Thread(target=self._hotkeys, daemon=True).start()
        threading.Thread(target=self._watchdog, daemon=True).start()
        self.log("Home 显示/隐藏 | 拖标题栏移动 | ✕ 退出并还原全部效果")
        self.log("💡 建议游戏显示模式改为「无边框窗口」, 切屏不卡", "gray")
        self.log("⚠️ 仅限单人战役, 多人使用会导致 VAC 封号!", "orange")

    # ---------- 界面 ----------
    def _build(self):
        f = ("Microsoft YaHei UI", 10)
        outer = tk.Frame(self.win, bg="#4a4a7a")   # 细边框
        outer.pack(fill="both", expand=True, padx=1, pady=1)
        # 标题栏 (拖动区 + 关闭)
        bar = tk.Frame(outer, bg="#1c1c2e")
        bar.pack(fill="x")
        t = tk.Label(bar, text=" MW2 (steam64)战役修改器 v2.6", bg="#1c1c2e", fg="#9db8ff",
                     font=("Microsoft YaHei UI", 10, "bold"))
        t.pack(side="left")
        self.status = tk.Label(bar, text="● 未连接", bg="#1c1c2e", fg="#888",
                               font=("Microsoft YaHei UI", 9))
        self.status.pack(side="left", padx=8)
        x = tk.Label(bar, text="✕ ", bg="#1c1c2e", fg="#ff7d7d",
                     font=("Microsoft YaHei UI", 10, "bold"), cursor="hand2")
        x.pack(side="right")
        x.bind("<Button-1>", lambda e: self._on_close())
        ab = tk.Label(bar, text="关于 ", bg="#1c1c2e", fg="#7fb0ff",
                      font=("Microsoft YaHei UI", 9), cursor="hand2")
        ab.pack(side="right")
        ab.bind("<Button-1>", lambda e: self._about())
        for w in (bar, t, self.status):
            w.bind("<Button-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)
        # 功能: 每个一行
        frm = tk.Frame(outer, bg="#14141c")
        frm.pack(fill="both", expand=True)
        self.vars = {}
        for key, label, desc in ROWS:
            row = tk.Frame(frm, bg="#14141c")
            row.pack(anchor="w", padx=10)
            v = tk.BooleanVar(value=False)
            self.vars[key] = v
            tk.Checkbutton(row, text=label, variable=v, command=lambda k=key: self._toggle(k),
                           bg="#14141c", fg="#e8e8f0", selectcolor="#33334a",
                           activebackground="#14141c", activeforeground="#e8e8f0",
                           font=f, relief="flat", highlightthickness=0).pack(side="left")
            tk.Label(row, text=desc, bg="#14141c", fg="#707090",
                     font=("Microsoft YaHei UI", 9)).pack(side="left", padx=6)
            if key == "speed":
                self.speed_spin = tk.Spinbox(row, from_=100, to=1000, increment=10, width=5,
                                             bg="#33334a", fg="#ffffff", buttonbackground="#33334a",
                                             insertbackground="#ffffff", relief="flat",
                                             font=("Microsoft YaHei UI", 9))
                self.speed_spin.delete(0, "end"); self.speed_spin.insert(0, "350")
                self.speed_spin.pack(side="left", padx=4)
                self.speed_spin.configure(command=self._speed_changed)
                self.speed_spin.bind("<KeyRelease>", lambda e: self._speed_changed())
        # 日志 (3 行)
        self.logbox = tk.Text(outer, height=3, bg="#101018", fg="#9fdca0",
                              font=("Consolas", 8), state="disabled", wrap="word")
        self.logbox.pack(fill="both", padx=6, pady=(2, 4))

    # ---------- 拖动 / 显隐 / 关闭 ----------
    def _drag_start(self, e):
        self._drag = (e.x, e.y)

    def _drag_move(self, e):
        if self._drag:
            dx, dy = self._drag
            self.win.geometry(f"+{self.win.winfo_x() + e.x - dx}+{self.win.winfo_y() + e.y - dy}")

    def _toggle_visible(self):
        try:
            if self.win.state() == "withdrawn":
                self.win.deiconify()
                self.win.attributes("-topmost", True)
            else:
                self.win.withdraw()
        except Exception:
            pass

    def _on_close(self):
        try:
            self.log("正在还原全部修改...")
            self.tr.restore_all()
        except Exception:
            pass
        self.tr.running = False
        try:
            self.win.destroy()
        except Exception:
            pass

    def _about(self):
        messagebox.showinfo("关于", (
            "MW2 (steam64) 战役修改器 v2.6\n"
            "Call of Duty: Modern Warfare 2 (2009) Steam 64-bit\n"
            "仅支持单人战役 (iw4sp.exe)\n\n"
            "热键 (与菜单一一对应):\n"
            "  F1 无敌      F2 无限弹药   F3 快速开火\n"
            "  F4 全自动    F5 无后坐力   F6 无散布\n"
            "  F7 爆炸子弹  F8 激光瞄准   F9 加速移动\n"
            "  F10 无枪口火焰  F11 无烟雾   F12 无屏幕血污\n\n"
            "  Home 显示/隐藏菜单 | 拖标题栏移动 | ✕ 退出并还原全部修改\n\n"
            "提示:\n"
            "  · 游戏建议使用「无边框窗口」显示模式\n"
            "  · 关闭无限弹药后, 手动换弹一次即恢复正常\n"
            "  · 全自动切换在松开扳机后的下一次射击生效\n\n"
            "⚠️ 多人模式使用会导致 VAC 封号!\n"
            "本修改器检测到多人模式会拒绝工作。"))

    # ---------- 日志 / 速度 ----------
    def log(self, msg, color="gray"):
        def _():
            self.logbox.configure(state="normal")
            self.logbox.insert("end", msg + "\n")
            self.logbox.see("end")
            self.logbox.configure(state="disabled")
        try:
            self.win.after(0, _)
        except Exception:
            pass

    def _speed_changed(self, *a):
        try:
            v = int(float(self.speed_spin.get()))
        except Exception:
            return
        self.tr.speed_value = max(100, min(1000, v))

    # ---------- 开关 ----------
    def _toggle(self, key):
        on = self.vars[key].get()
        self.tr.features[key] = on
        if not self.tr.pm:
            return
        if key == "god":
            if on:   # 立即写一次, 不等循环
                data = struct.pack("<i", HEALTH_VALUE)
                for rva in HEALTH_RVAS:
                    self.tr.write(self.tr.base + rva, data)
            self.log(f"{'[+] 开启' if on else '[-] 关闭'}: 无敌")
        elif key == "ammo":
            if on:   # 立即写一次
                data = struct.pack("<i", AMMO_VALUE)
                for rva in AMMO_RVAS:
                    self.tr.write(self.tr.base + rva, data)
            self.log(f"{'[+] 开启' if on else '[-] 关闭'}: 无限弹药 (关闭后手动换弹一次即回正常)")
        elif key == "rapid":
            r = self.tr.rapid_ensure(on)
            if r is on:
                self.log(f"{'[+] 开启' if on else '[-] 关闭'}: 快速开火")
            elif r is None:
                self.log("[-] 快速开火补丁失败: 字节不符(游戏已更新?)", "orange")
        elif key == "speed":
            if on:
                self.log(f"[+] 开启: 加速移动 (速度 {self.tr.speed_value})")
            else:
                self.tr.dvar_restore(["speed"])
        elif key in DVAR_BOOL_KEYS:
            if on:
                if self.tr.dvar_ok(key):
                    self.log(f"[+] 开启: {DVARS[key][4]}")
                else:
                    self.log("[-] dvar 校验失败 (游戏已更新?)", "orange")
                    self.vars[key].set(False)
                    self.tr.features[key] = False
            else:
                self.tr.dvar_restore([key])
        elif key == "muzzle":
            if on and self.tr.pm:
                self.tr.muzzle_ensure(True)
                self.log("[+] 开启: 无枪口火焰")
            elif not on:
                self.tr.muzzle_ensure(False)
                self.log("[-] 关闭: 已恢复全部枪口焰")
        elif key == "fullauto":
            if on and self.tr.pm:
                self.tr.fullauto_ensure(True)
                self.log("[+] 开启: 全自动 (单发/半自动/点射→FULLAUTO)")
            elif not on:
                self.tr.fullauto_ensure(False)
                self.log("[-] 关闭: 已恢复原射击类型")
        elif key == "nospread":
            if on and self.tr.pm:
                self.tr.nospread_ensure(True)
                self.log("[+] 开启: 无散布 (弹着点必中)")
            elif not on:
                self.tr.nospread_ensure(False)
                self.log("[-] 关闭: 已恢复原散布")
        elif key == "norecoil":
            if on:
                if all(self.tr.dvar_ok(k) for k in ("nrx_scale", "nrx_min", "nrx_rand")):
                    self.log("[+] 开启: 无后坐力 (含弹道kick冻结)")
                else:
                    self.log("[-] dvar 校验失败 (游戏已更新?)", "orange")
                    self.vars[key].set(False)
                    self.tr.features[key] = False
            else:
                self.tr.dvar_restore(["nrx_scale", "nrx_min", "nrx_rand"])
        elif key == "noblood":
            if on and self.tr.pm:
                self.tr.noblood_apply(True)
            elif not on:
                self.tr.noblood_apply(False)
            self.log(f"{'[+] 开启' if on else '[-] 关闭'}: 无屏幕血污 (命中血雾保留)")
        else:
            self.log(f"{'[+] 开启' if on else '[-] 关闭'}: {key}")

    def _hotkey_toggle(self, key):
        """热键触发的切换, 在主线程执行 (tkinter 变量操作必须主线程)"""
        v = self.vars[key]
        v.set(not v.get())
        self._toggle(key)

    # ---------- 热键 (含 Home 显隐) ----------
    def _hotkeys(self):
        user32 = ctypes.windll.user32
        state = {vk: False for vk in HOTKEYS}
        while True:
            for vk, key in HOTKEYS.items():
                down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
                if down and not state[vk]:
                    self.win.after(0, lambda k=key: self._hotkey_toggle(k))
                state[vk] = down
            hd = bool(user32.GetAsyncKeyState(VK_HOME) & 0x8000)
            if hd and not self._home_down:
                self.win.after(0, self._toggle_visible)
            self._home_down = hd
            time.sleep(0.05)

    def _watchdog(self):
        """自动连接/重连 + 状态更新 + 游戏退出时自动关闭功能"""
        while True:
            try:
                found = self.tr.find_game()
                if found and self.tr.features["rapid"]:
                    self.tr.rapid_ensure(True)
                def _st():
                    if found and self.tr.validate_offsets():
                        self.status.configure(text=f"● 已连接", fg="#6f6")
                    elif found:
                        self.status.configure(text="● 偏移失效(更新?)", fg="#fa6")
                    else:
                        self.status.configure(text="● 未连接", fg="#888")
                self.win.after(0, _st)
                if not found and self.tr.pid:
                    self.tr.detach()
                    self.tr._muzzle_backup.clear()   # 游戏已退出, 备份失效, 只清不恢复
                    self.tr._spread_backup.clear()
                    self.tr._fullauto_backup.clear()
                    self.tr._overlay_backup = None
                    self.tr._persist_save()
                    for k in self.vars:
                        self.vars[k].set(False)
                        self.tr.features[k] = False
            except Exception:
                pass
            time.sleep(1)

    def run(self):
        self.win.mainloop()
        self.tr.running = False
        self.tr.restore_all()   # 兜底还原 (非 ✕ 退出路径)

if __name__ == "__main__":
    # 单实例互斥: 多实例会互相覆盖开关状态 (表现为"关了还在生效")
    _k32 = ctypes.windll.kernel32
    _k32.CreateMutexW(None, False, "MW2_SP_Trainer_SingleInstance")
    if _k32.GetLastError() == 183:   # ERROR_ALREADY_EXISTS
        _r = tk.Tk(); _r.withdraw()
        messagebox.showwarning("MW2 战役修改器", "修改器已经在运行了!\n\n多开会互相干扰 (关了还生效/开了不生效)。\n请使用已有实例。")
        sys.exit(0)
    App().run()
