# MW2 (2009) Steam 64-bit 修改器 — 逆向发现记录

游戏: C:/Program Files (x86)/Steam/steamapps/common/Call of Duty Modern Warfare 2
进程: iw4sp.exe (x64, 2026-11-03 更新版), PID 本次 = 29160
本次模块基址: 0x7FF60E360000 (ASLR 每次启动会变, 只记录相对偏移)

## 弹匣弹药 (int, 已验证)
写入 50 后 HUD 立即变化, 随开枪递减, 确认为真实弹药。
5 个活跃拷贝 (模块相对偏移 = 绝对地址 - 基址):
- +0x40CE34  (0x7FF60E76CE34)
- +0x417AD8  (0x7FF60E777AD8)
- +0x422794  (0x7FF60E782794)
- +0x53608C  (0x7FF60E89608C)
- +0xEE3C4   (0x7FF60F24E3C4)  ← 驱动 HUD 显示的那个
锁定策略: 5 个一起冻结。
注: 周边字节大量为 0, AOB 特征码不唯一 (226 命中), 故采用
"静态偏移 + 运行时数值校验 + 失效时内置自动重扫" 方案。

## 血量 (int, 已验证 ✅)
满血 = 100, int 类型 (不是 float), 自动回血, 45 秒火力硬抗冻结测试通过。
模块内活跃镜像 (模块相对偏移):
- +0x40CC2C
- +0x4178D0  (掉血验证: 100→70)
- +0x42258C  (同上)
- +0x535E84  (同上)
- +0xD9E1D4  (同上)
- +0xEEE1BC  (同上, 与弹药+0xEEE3C4 相邻同区, 间隔 0x208)
冻结策略: 5-6 个镜像一起每 20ms 写回 100。
注意: 堆上候选(如 0x24F22D1A230)不跟掉血, 不是真血量; 堆地址会漂移, 全用模块静态区。
勘误: 此前 FINDINGS 里弹药+0xEE3C4 是算错了, 正确是 +0xEEE3C4。

## 弹匣弹药 (int, 已验证 ✅)
正确偏移: +0x40CE34, +0x417AD8, +0x422794, +0x53608C, +0xEEE3C4 (驱动HUD)
结构体每 0xC 字节一个槽位 (已全部差分验证):
  +0x00 武器槽1弹匣 | +0x0C 武器槽2弹匣 | +0x18 手雷(3→2验证) | +0x24 闪光弹(4→3验证)
HUD 用弹药图标显示(非数字)。

## 代码类功能 (进行中)
参考 FRF 论坛 32 位 CT 表 (iw4sp.CT, 已下载到本目录), x64 版需重新定位:
- GodMode(32位): 数据补丁 iw4sp.exe+AA77F0, 字节 00 0C 01 00 11 → 01 0C 01 00 11 (玩家状态标志位, 首字节为 god 标志)
- Inf.Ammo(32位): aob `01 41 04 5F 5E` = add [ecx+04],eax; pop edi; pop esi → NOP add
- No Reload(32位): aob `29 54 88 04 5E` = sub [eax+ecx*4+04],edx; pop esi → NOP sub (开火扣弹指令, 特征: [reg+reg*4+04])
- No Recoil(32位): hook +3FFA1 的 fstp [ebx+2C4], 改写为 -300 抵消 (后坐力浮点字段偏移 2C4)
- Rapid Fire(32位): aob `89 85 EC 01 00 00` = mov [ebp+1EC],eax (写入下次可开火时间) → NOP

x64 实测结果:
- [x] playerState 布局与 32 位版一致: kick 字段 ps+0x2BC/0x2C0/0x2C4/0x2C8, 开火时间 ps+0x1EC 均有代码引用
- [x] 血量在 playerState 内偏移推断为 +0x308 (静态血量镜像 -0x44 = ps+0x2C4 kick pitch)
- [x] rapidfire 补丁 @+0x7FD4C (mov [rdi+1EC],eax) → NOP 后射速无变化, 该点不是射速写入点
- [x] norecoil 代码补丁 (+0x1EAA50/+0x1EAA8E mov [rdx+2C4],eax; +0x15B583/+0x831E8 movss) 全部无效 → 摄像机不读 .data 静态镜像的 kick
- [x] 冻结 +0xEEE1BC 镜像的 -0x48/-0x44/-0x40 (ps+0x2C0/2C4/2C8) 无效 → 同上
- [!] 事故1: 把 kick 冻结扩展到全部 6 个"血量镜像"导致游戏崩溃 — 那些结构体不全是 ps 副本,
     错误偏移写入踩坏数据。教训: 只对已验证的 playerState 真身操作。
- [!] 事故2: 对堆内候选 0x27402310C44 周边监控确认了 7 个 kick 联动字段
     (+0x0004,+0x000c,+0x012c,+0x0054,+0x01d4,-0x00e4,-0x0034, 开枪时跳到 ~0.41),
     但 100Hz 冻结循环导致游戏卡死退出 — 堆内可能混有指针/关键状态。
     结论: 堆内存高频写 = 危险; 模块静态区写(血量/弹药冻结)实测安全。
- 后续方案: 快速开火走代码补丁 +0x81129 (mov [rdi+1EC],eax, 把 [rdx+0x3A8] 武器射速延迟写入 ps);
  无后坐力走事件驱动单次写(检测 kick 跳动才写, 且校验目标值非指针)。
- [x] 快速开火最终结论: +0x7FD4C / +0x81129 NOP / +0x81123 (mov eax,1 强制1ms延迟) 全部无效
     → ps+0x1EC 在 x64 版不是射速控制字段, 此路不通。全部补丁已还原。
- [x] 静态搜索: .text 中无任何 RIP相对/数组位移 引用弹药静态地址 → 弹药经由指针链访问, 静态追不动。
- [x] 硬件断点调试器 (hwbp2.py, DR0-DR3 监视4个弹药镜像): 首次因 ctypes 64位句柄截断导致
     Toolhelp 线程枚举返回空(已改用 psutil.Process.threads()), 第二次部署期间游戏卡死被强停。
     该方案在 Python 轮询下太脆弱, 搁置; 后续如需继续, 建议 x64dbg 交互调试:
     对弹药地址下硬件写断点 → 找到开火处理函数 → 射速/后坐力逻辑都在旁边。
- 布局勘误: 视角角不在 ps+0x2A8 假设位置(指纹筛选 209 个候选 pitch/yaw 全 0, 假设不成立);
  血量在 ps 内偏移 +0x308 的推断同样存疑, 勿依赖。

== 2026-11-05 下午: 拿到 32 位官方 CT 表 (iw4sp.CT), 手法全部解密 ==
- GodMode/隐身: 纯数据标志, 同一地址 iw4sp.exe+AA77F0 的 5 字节 00 0C ?? 00 11,
  首字节 00=正常 / 01=God / 04=对敌隐身 (实体状态枚举, 非代码补丁)
- Inf.Ammo: NOP `01 41 04` = add [ecx+04],eax (扣弹指令, 后跟 5F 5E pop)
- No Reload: NOP `29 54 88 04` = sub [eax+ecx*4+04],edx (特征 [reg+reg*4+4] 与 x64 +0x84FFA 同形)
- Rapid Fire: NOP `89 85 EC 01 00 00` = mov [ebp+1EC],eax → 32 位改的就是"开火后写入下次可开火时间"
- No Recoil: hook iw4sp.exe+3FFA1 的 fstp [ebx+2C4], 保留写入但覆写值 (float)-300
- No Spread: NOP 3 处散布值存储 (D9 11 / D9 19 / 0B D0 89 11 中的写内存部分)

== 开火状态机完整映射 (fire_func3.txt +0x83890~+0x84276) ==
- +0x83890 函数 = 换弹开始 (被大状态机 +0x81810 调用): 写换弹时长到 [slot*0x1C+0x1F0]
- +0x83A40 函数 = 开火开始: 写 weaponState(slot+0x12 数组)=6 (FIRING),
  A类(def+0x54==1): 0x1F0=[def+0x3A4] 开火间隔, 0x1EC=0;
  B类(def+0x54!=1): 0x1F0=[def+0x388], 0x1EC=[r15+0x3C], 0x1F4=[def+0x614]*[r15+0x3C]+[def+0x388]
- +0x83CA0 函数 = 帧更新: 递减 0x1F4/0x1EC/0x1F0; 0x1F0 归零瞬间返回 1 (射击节拍);
  state==6 时 +0x83DA3 写 0x1EC = f([global+0x10]) 下一发延迟
- 扫描勘误: verify_rf.py 曾把 buffer 索引当 RVA (整体偏 +0x1000), 打印的地址需 +0x1000 才是真 RVA;
  之前 patch.py 的 norecoil 地址并没有错

== 快速开火 v8 (rfast1~4, 已应用待验证) ==
- rfast1: +0x83B0F mov eax,[rsi+0x3A4] -> mov eax,1 (A类 weaponTime=1ms)
- rfast2: +0x83B5F mov eax,[rsi+0x388] -> mov eax,1 (B类 weaponTime=1ms)
- rfast3: +0x83B77 NOP7 (B类 0x1EC 写入抑制, 对应 32 位 CT 手法)
- rfast4: +0x83DA3 NOP7 (state==6 连射延迟写入抑制)
- 注意: x64 不能直接 NOP weaponTime 写入 (0x1F0==0 时帧更新直接返回 0 不开火 → 变半自动),
  所以用 eax=1 缩短间隔; 0x1EC 写入则可以直接 NOP
- [!] v8 首轮实测(4补丁全上): 开不了火 → 全部还原。定位: rfast3(NOP B类0x1EC写入)致命——
     x64 的 0x1EC 是武器逻辑节拍计时器, 必须>0并倒数归零, 开火逻辑块才会运行;
     0x1EC==0 时帧更新直接跳过逻辑块 → 无法开火。与32位语义相反, 不能照抄NOP手法。
- v8 二轮: 仅 rfast1+rfast2 (0x1F0 间隔->1ms, 0x1EC 写入保持原样), 待验证。
- [x] v8 二轮实测(rfast1+2): 仍不能开火 → 还原。结论: t1F0(weaponTime) 是 reload/调用方节奏字段,
     改成 1ms 会打乱调用方 → 禁止碰 t1F0。
- [x] 突破: observe_ps.py 实时观测 ps 静态副本(base+0x40CAE0 等5个同步镜像, 弹药槽-0x354定位):
     开枪瞬间 state(0x1F8):0→6 且 t1EC(0x1EC):0→N(26~75ms 随机); t1EC 每帧递减;
     归零瞬间 state:6→0 → 才能开下一枪。t1EC = 每发间隔, 初值 = [r15+0x3C] (B类路径 +0x83B73 加载)。
     完整射击循环: 触发→fire-start(state=6,t1EC=间隔)→t1EC倒数归零→state=0→下一发。
- v9 补丁 rfast5: +0x83B73 mov eax,[r15+0x3C](41 8B 47 3C) -> xor eax,eax;inc eax(31 C0 FF C0)
     t1EC=1ms, 计时器循环完整, 不碰 t1F0/0x1EC 写入。已应用待验证。
- [x] v9 rfast5 实测成功! 射速大幅提升, 换弹正常, 无副作用。
     快速开火最终方案: +0x83B73 mov eax,[r15+0x3C] -> xor eax,eax; inc eax (4字节对4字节)。
- [x] 已集成进 mw2_trainer.py v1.1 (F3 开关, 字节校验+幂等+游戏重启自愈), PyInstaller 重新打包完成。
     注意: 当前游戏进程里 rfast5 补丁仍在生效(CLI 测试所留); 修改器 F3 默认关, 开启时幂等处理。

== 2026-11-05 16:24: dvar 大丰收 (find_dvars.py 自动定位: 搜dvar名字符串→反查指针→+0x10=当前值) ==
- bg_forceExplosiveBullets @值+0x1ADA2C0 (int, 0=关): 描述"all bullet weapons will fire explosive rounds"
- laserForceOn @值+0x1AD8220 (int, 0=关)
- g_speed @值+0x1ADE700 (int, 默认190)
- 无后坐力 dvar 四件套: bg_viewKickScale=0.8 / Max=90.0 / Min=5.0 / Random=0.4
  (值+0x1AD9000 / +0x1AD9060 / +0x1AD90C0 / +0x1AD9120, float)
  方案: 冻结 Scale/Min/Random=0 (Min=5 必须清零, 否则 clamp 会强制 5 度 kick)
- dvar_t 布局: +0x00 name指针, +0x0C 类型(int: bool=0? float=1? int=5), +0x10 当前值, +0x20 锁存副本
- 校验手段: dvar_t+0x00 指针解引用读回名字字符串比对
- 已集成 v1.2: F4 爆炸子弹 / F5 激光 / F6 无后坐力 / F7 加速移动(Spinbox 100-1000, 默认350), 待验证

== 2026-11-05 16:40: 无后坐力确认成功 (v1.2 F6 dvar 冻结方案) ==
- 完整机制链: kick 计算函数 +0xB0900 (读 bg_viewKick 四 dvar, 值经 [dvar指针表0x3DD500]+0x10)
  → 写静态累加器 0x432054/0x432058/0x43205C (float)
  → 消费端 +0xC15C9/+C1614/+C1628 读入视角计算
- F6 (dvar Scale/Min/Random=0) 实测: 累加器全程 0, 无可见上抬 ✓
- ps+0x2C4 (kick pitch) 开枪时跳 255 后衰减 = 弹道层后坐力, 摄像机不读它,
  用户无感; 如需弹道也归零可冻结 5 个 ps 镜像的 +0x2C4 (未实施)
- v1.2 实测结果: F4 爆炸子弹✓ F5 激光✓ F6 无后坐力✓ F7 加速移动✓
- 剩余: 无散布 (无 dvar, 需按 32 位 CT 手法找散布写入指令, 3 处 fstp 的 x64 对应物)
- [x] v1.3 新增: 无烟雾 F8 (fx_drawClouds=0, 枪口烟/爆炸烟) + 极简画面 F9 (fx_draw=0, 全特效含枪口火焰)
     dvar 定位: fx_drawClouds 值@+0x1ACE680, fx_draw 值@+0x1ACE200 (bool, 默认1)

== 2026-11-05 17:2x: 无枪口火焰 F9 + 无散布 F10 (v1.4→v1.5) ==
- F9 无枪口火焰最终方案: 武器定义表 +0x3EE320 ([表+id*8]=def指针, 35个有效),
  def+0x70=viewFlashEffect / def+0x78=worldFlashEffect 指针置空。
  只去枪口焰/火光, 命中/爆炸/音效全保留 (用户明确要求保打击感)。
  每秒重扫武器表 (关卡重载后 def 地址会变!); 关闭时从 _muzzle_backup 恢复。
  教训: fx_backup_w7.json 那轮失败就是关卡重载 def 换地址, 一直写旧对象。
- 无散布最终方案 (引擎原生覆盖机制):
  散布计算函数 +0x7F4E0: xmm2=[def+0x4A8]腰射基数 × stance乘数[def+0x4B8/0x4BC],
    clamp 到 [def+0x490, def+0x4A4] 的 min/max → ps+0x2CC = 当前散布量
  BG_GetSpread +0x864A0: cmp dword[rcx+0x2D0],2 → 相等时直接用 ps+0x2CC 作散布
    = 引擎内置 setspreadoverride 机制!
  写法: 5 个 ps 镜像 +0x2CC=0 (int, 散布=0) + +0x2D0=2 (int, 开覆盖) → 弹着点必中准星
  备份: spreadoverride_backup.json (5镜像原始值全为 2CC=0/2D0=0)
  每帧循环维持 (20ms), 关闭恢复备份; 全武器自动生效, 不碰武器 def, 换关卡无忧。
- 散布失败的弯路 (轮1~4): 直接清 def 的 11 个散布字段/6个min/max/0x48C/0x4A8/0x4AC/0x4D4/0x4D8
  → 要么无效要么随机弹着点; 轮1 清0x4A8看似有效其实是把基数清了但 stance/衰减仍起作用。
  根因: 关卡重载 def 换地址 + 散布是运行时算出来的, 改静态字段不彻底。
- F6 增强 (v1.5): norecoil 开启时同时冻结 5 镜像 ps+0x2C4=0 (弹道层 kick),
  治快速开火时视角/弹着点往左右上漂、松手回落的现象。
- v1.5 集成: F10 无散布 (nospread_ensure: 备份→写0/2→循环维持→关闭恢复),
  F6 加 0x2C4 冻结, PyInstaller 重打包完成。

== 2026-11-05 17:3x: F11 全自动 (单发变连发) ==
- fireType 字段: def+0x64 (int32)。10 把已知射击类型的武器差分验证:
  0=FULLAUTO (m4/glock/p90/stinger), 1=SINGLESHOT/半自动 (usp/deagle/cheytac栓动/m21半自动/spas12),
  3=三连发 (m16)。+0x50 是武器类别 (AR=4/SMG=3/霰弹=1/狙击=6/发射器=7/盾=15), 不是 fireType。
- 方案: 遍历武器表 80 槽, fireType∈{1,2,3,4} 备份后写 0 (FULLAUTO); 每秒重扫覆盖换关卡;
  关闭恢复原值。与 F9 muzzle 同结构。
- 武器内部名在 def 前面 (def-0x9 起倒着找), def+0x00 不是名字指针 (x64 布局)。
- v1.6 集成 F11, 待用户验证 (栓动/泵动武器连发时动画可能怪, 待反馈)。
- [x] F11 用户验证: 除双持 ranger 外全部全自动。原因: ①武器表实际 ~139 槽 (首版只扫 80,
  80+ 是双持/附件变体) ②ranger fireType=5 (双管齐射类型, 不在 1~4 补丁集)。
- 修复: 扫描 140 槽, 补丁集 1~5 (实测全表 fireType 只有 {0,1,3,5}), F9 muzzle 同步扩到 140 槽。
- 已在线修补当前进程 10 个漏网武器 (41,81,91,95,99,100,117,118,119,123) 供立即验证。

== 2026-11-05 17:49: 双持左手弹药 (F2 补全) ==
- 用户反馈: akimbo ranger 全自动后右手正常, 左手打空要求换弹 (F2 开着)。
- 快照差分定位: 左手弹药 = ps+0x37C (弹药数组槽3 int2 = 弹药镜像+0x28)。
  快照时=0 (左枪空卡换弹), 用户换弹后=2 (双持 ranger 每枪 2 发)。右枪计数 = 槽3 int1(+0x24) 已被 F2 冻结。
- 修复: AMMO_RVAS 增加 +0x28, F2 冻结值 60 覆盖左手; 已在线写 60 即时生效。
- 快照法: 用户操作前后各存一份 ps+0x0~0x800 (akimbo_snap1.json) 差分, 比轮询监控更省事。

== 2026-11-05 17:5x: v1.7 悬浮菜单 GUI 重构 ==
- 界面: 无边框半透明 (alpha 0.86) 悬浮菜单, overrideredirect+topmost, 每功能一行
  (复选框+说明内联), 速度 Spinbox 内联在同一行; 标题栏可拖动; 右上 ✕ 退出
- Home 键 (VK 0x24) 显示/隐藏菜单 (热键线程轮询, after 调度回主线程)
- 菜单/热键重排 (语义分组): F1无敌 F2无限弹药 F3快速开火 F4全自动 F5无后坐力
  F6无散布 F7爆炸子弹 F8激光 F9加速移动 F10无枪口火焰 F11无烟雾
- 退出还原: Trainer.restore_all() — rapid字节还原/dvar恢复默认/muzzle/nospread/fullauto
  备份恢复; god/ammo 停止冻结即可。✕ 和 run() 退出路径都调用, 幂等。

== 2026-11-05 18:0x: v1.8 响应性修复 ==
- 用户反馈: 关弹药/开全自动响应慢。分析:
  ① 关弹药后弹匣里已冻结的 60 发要打完才见消耗 = 感知问题, 关闭后手动换弹即回正常
  ② 全自动切换时若未连接要等循环重扫 (原 1s) → 降到 0.5s; _toggle 已同步调用 ensure
  ③ 根治项: 用户常开多实例, 旧实例按自己的开关状态继续写内存 → 加 CreateMutexW
     单实例互斥, 第二个实例弹窗拒绝
- 优化: 主循环 20ms→10ms; 无敌/弹药启用时 _toggle 立即写一次不等循环;
  热键切换经 win.after 调度到主线程执行 (tkinter 变量操作线程安全)
- v1.9: 标题改为 "MW2 (steam64)战役修改器 v1.9"; 启动日志加"建议无边框窗口模式"提示;
  标题栏加「关于」按钮 (热键表+使用提示+VAC警告)。无功能改动。

== 2026-11-05 22:2x: v2.0 dvar 动态定位 (重要) ==
- 用户报 F5/F7/F8 dvar 校验失败。诊断: 游戏本体没更新 (RF字节/武器表/血量偏移全正常),
  但 dvar 池整体位移 -0x60 (本会话多注册了一个 dvar, fx_drawClouds 除外)。
  结论: dvar 注册顺序跨会话不稳定, 硬编码 dvar 地址天然不可靠!
- 方案: trainer 内置动态定位 _resolve_dvars() — 模块内搜名字字符串(.rdata) -> 反查
  指针(.data) -> dvar_t+0x10=值; 用默认值匹配做候选校验, 无匹配用首个可读候选。
  硬编码 RVA 仍是快速路径 (名字校验通过即用), 失败才触发全模块扫描 (0x200000 分块,
  实测 0.58s/7个dvar)。每次附加重置缓存重新快速路径验证。
- 新 dvar 值地址 (本会话): explosive=0x1ada260 laser=0x1ad81c0 scale=0x1ad8fa0
  min=0x1ad9060 rand=0x1ad90c0 speed=0x1ade6a0 (全部 -0x60)
- v2.0: 主循环 dvar 写入统一走 dvar_write(), 附加时记录 SizeOfImage。

== 2026-11-06 09:3x: v2.1 F12 无血雾 ==
- exe 内确认存在 dvar: cg_blood (血液特效总开关) / cg_bloodLimit / cg_bloodLimitMsec / hud_bloodOverlayLerpRate
- F12 = cg_blood 冻结 0 (受击血雾/血迹全关), DVARS rva=0 走纯动态定位 (游戏重启地址漂移免疫)
- 开启时写 0, 关闭恢复 1; 退出还原已纳入。首次开启会触发一次 ~0.6s 全模块扫描。
- heredoc 教训: bash heredoc 里 python 脚本的 \n 会被破坏, 多行替换改用 Edit 工具

== 2026-11-06 11:4x: v2.2 F12 补充受伤屏幕血污 ==
- 用户反馈 F12 后受伤仍满屏血污。那是独立系统: 玩家受伤屏幕血污 overlay,
  dvar = hud_bloodOverlayLerpRate (exe 内确认存在)。cg_blood 只管命中血雾/血迹。
- 方案: F12 同时冻结 hud_bloodOverlayLerpRate=0; 开启时捕获原始值, 关闭/退出还原时写回。
- _toggle 对 noblood 走专用分支 (从 DVAR_BOOL_KEYS 移出), noblood_apply(on) 统一处理。
- 备选未用: cg_drawDamageFlash (受击红闪, 用户未要求)。
- v2.3: 用户要求命中血雾保留 → F12 只冻结 hud_bloodOverlayLerpRate (受伤屏幕血污),
  cg_blood 条目从 DVARS 移除, 改名「无屏幕血污」。关闭/退出恢复捕获的原值。

== 2026-11-06 11:5x: v2.4 下挂榴弹速射 (F3 扩展) ==
- 用户报 M203 快速射击不生效。监控 (gl_monitor.log) 实测 GL 开火节奏:
  榴弹路径不走 F3 补丁的 [r15+0x3C] 间隔读取, 而是打完强制进入
  状态8(装填动画, t1F0=1449ms) + t1EC=2549ms / 状态2(节拍, t1EC=650ms),
  两个阶段都靠 t1EC 倒计时放行 (t1F0 先归零也不放行)。
- 方案: F3 开启时主循环对 4 个武器槽检测 状态∈{2,8}, 把 t1EC 压到 1ms → GL 连续速射。
  副作用: 若普通换弹也用状态8则换弹变即时 (F2 开着时换弹本来就少触发, 待用户反馈)。
- 教训: str.replace 不匹配时静默跳过! 插入代码后必须 grep 验证位置。
- 反汇编: 换弹函数 0x83780 (state=17/0x11, t1EC=def+0x3A4), 另一路 0x83809
  (state=20/0x14, t1EC=def+0x3A8, t1F0=def+0x394); 状态 6/8 的写入点在别处(寄存器间接)。

== 2026-11-06 12:1x: v2.5 标枪不锁定修复 ==
- 用户报标枪(Javelin)不锁敌。监控实测: 锁定在状态6进行(t1EC~1027ms 正常递减),
  但 17.32s 处倒计时 46→993 被重置 = 锁定快完成被打断。
- 推断: F4 全自动把标枪 fireType 1→0, 按住开火时引擎反复触发开火尝试, 重置锁定进度。
- 修复: fullauto_ensure 读 def+0x50 (weaponClass), class∈{7发射器,9手雷,12榴弹挂件} 跳过不改。
  注意: 升级后需把 F4 关/开一次 (或重开关卡) 才能把已改成 0 的标枪 fireType 恢复为 1。

== 2026-11-06 12:4x: v2.6 全功能还原审计 + 备份持久化 ==
- 用户要求审计"关闭功能是否真消除影响"。实测当前进程: F3补丁位/全部dvar/散布覆盖 都已正常还原 ✓
  (hud_bloodOverlayLerpRate=0.3 是捕获还原的正确原值, 不是残留; 我此前假设默认1.0错误, 已修正)
- 发现两类进程被杀残留: ①发射器/榴弹 fireType=0 ×14 (F4, 标枪锁不了元凶) → 已当场恢复单发
  ②枪口焰FX置空 ×15 (F10, 备份随进程丢失无法凭空恢复) → 需重开关卡自愈
- v2.6 加固: 备份持久化 trainer_backups.json (muzzle/fullauto), 重启修改器自动采纳残留
  (仅当内存中该武器仍处于补丁态才采纳, 游戏重启后指针失效自然失配); 游戏退出清空持久化;
  watchdog 退出补 _overlay_backup 清理。
- 还原覆盖面: ✕ 退出 restore_all 覆盖全部 12 功能; 强杀进程 → 武器def类残留靠 v2.6 持久化,
  dvar 类残留靠下次开关/restore_all 或重开关卡。
