# 校园跑「刷入」项目调研 + codex007 submit 模块

> 目标：给 codex007 加"真正刷入平台"（协议级提交）能力。本文件记录全网同类
> 项目调研结论，以及本项目 `src/submit/` 的实现范围与风险。

## 一、"刷入" 到底指什么（两条路线）

1. **生成 FIT/TCX 文件**（codex007 原有路线）：产数据文件，手动导入 Keep/Garmin。
   不碰平台服务端，最安全。
2. **协议级提交**（本次新增）：直接对接运动世界校园 / 乐跑 / 云运动等 App 的
   私有协议，登录 + 生成 + 提交到平台。风险全在使用者账号上。

`src/submit/` 走的是第 2 条，目标平台默认 **运动世界校园**（资料最全、逆向最成熟）。

## 二、同类项目分级（按"刷入"成熟度）

| 项目 | 思路 | 成熟度 / 可借鉴点 |
|------|------|-------------------|
| **IRmsk/pace-forge**（纯 Rust，122★，活跃） | 运动世界校园协议完整还原 | 天花板。NetSecKit 信封 + 极验本地解 + 八类自检 + 提交台账，全部实测验证 |
| **YanamiNeko/NekoSportsWorldTool**（Rust+egui，已停更）/ **HAXOO7/runOO7**、**enn777/run**（其 fork，活） | 运动世界校园协议完整链路 + Android APK 打包 | 同源谱系。借鉴点：4 道在线门（cheatlist/policy/daily-cap/valid-window）、47 字段提交体逐 key 对齐、stride 主导 + OU 拟人化步频、OBS 双 key（本地时区+rrid）、官方卡路里/功率公式 |
| ship-it-sign/yunyundong（44★） | 云运动 / LePao 协议复现，一键合格跑 | 多平台协议适配思路 |
| wmuj/budao-lepao（54★） | MuMu 模拟器 + OCR + 寻路 | 不逆向协议、绕着走的路线 |
| xetq/bu-ai-pao-bu-skill（9★，活跃） | 爱跑步 finishRun 双层加密协议还原 | 小范围针对性逆向 |
| HOG-StarWatch/FitTool、Alpha-Auxiliary/fitGenerator（各 20★） | 地图画线生成 FIT | 同类（非刷入），轨迹绘制 UX 可参考 |

**结论**：真"刷入"以 pace-forge 为基准，它解决的核心是"数据经不起看"——
① 步频/步幅/速度三者自洽（`v = cadence/60 × stride`）；② 10 秒分桶用 OU 均值回归
而非白噪声（一阶自相关要高于白噪声上界）；③ 时间戳按速度反推、总时长最大余数法精确对齐。

> **Neko 谱系补充（2026-11 复核）**：NekoSportsWorldTool 已停更，但其 fork
> HAXOO7/runOO7、enn777/run 仍活（同包名 org.nekosportsworld.tool）。本次从
> runOO7 移植：`src/submit/gates.py`（4 在线门）与 `src/submit/submit_body.py`
>（43-key 提交体，含 signature/originalSign）；并据其 `track/generator.rs` 的
> 真人记录拟合把 `src/core/cadence_generator.py` 升级为 stride 主导 + OU 模型。
> 不照搬：Android 壳 / egui UI / 自动更新 / vendor（Rust 依赖）与 Python 架构不兼容。

## 三、codex007 的 src/submit/（本项目实现）

从 pace-forge 移植到 Python 的部分（逐位对齐，带黄金向量自检）：

- `const.py` —— NetSecKit 4.2.4 常量（RSA 公钥 / 盐 / 主机）
- `kdf.py` —— 三段式 KDF（byte_hash → feistel → final_mix），**已对 Rust 黄金向量逐位验证通过**
- `sign.py` —— 加盐 MD5 签名（tokenSign / signature），**已对黄金向量验证通过**
- `envelope.py` —— 请求信封 + 响应解密（AES-128-CBC 全零 IV + RSA-1024）
- `geetest.py` —— 极验 v4 本地求解（OpenCV NCC 缺口识别 + PoW + RSA/AES w 参数）
- `client.py` —— 设备指纹（按账号隔离持久化）+ 请求头组装 + 收发解密
- `selfcheck.py` —— 八类提交前自检（时间轴 / 里程 / 坐标 / 打卡点 / 分桶 / 采样节奏 / 配速步频 / 物理合理性）
- `obs.py` —— OBS 对象存储明细上传（本地时区 objectKey）
- `login.py` —— 登录（极验 + 密码）
- `flow.py` —— 刷入编排：自检 → 四道闸门 → 台账（防同段重复）→（可选）提交

**默认 dry-run**：`SubmitFlow.allow_submit` 默认 False，只跑自检、不发任何写请求。
台账（`~/.codex007/submissions/<uid>.jsonl`）只在真正提交时写，dry-run 不写。

CLI：`python main.py brush --date ... --distance ... --uid ... [--submit]`

## 四、风险与免责声明（必须保留在最终产品里）

- 这是第三方应用私有协议的逆向实现，请求会真实落到你的账号。
- 仅用于学习研究；务必只用自己的账号、自行判断所在学校/平台的合规性，后果自负。
- 提交入口默认关闭；异常提交会被服务端计数，累计触发风控会连正常提交一起拦。
- 协议常量是实机经验值，厂商换版本可能全部失效。

## 五、已知未做 / 待补
- 登录 / OBS / 真实提交尚未用真实账号联调（需手机号 + 密码 + 目标学校）；`_submit_to_server` 仍默认 fail-closed（未登录 / 未联调时拒绝发写请求）。
- 完整 47 字段报文与四道在线门 **本次已落地**（`src/submit/submit_body.py` + `src/submit/gates.py`）；真实 POST 需登录态可用后再放开。
- 极验缺口识别用 OpenCV NCC 近似，精度不如 Rust 侧手调 Canny+NCC；失败会自动换图重试。

## 五（续）、本次（2026-11）已落地
- src/submit/gates.py —— 4 道在线门（cheatlist / policy / daily-cap / valid-window），移植自 Neko runOO7 pi/{cheat,policy,records}.rs。
- src/submit/submit_body.py —— 43-key 提交体 + 10s 窗 + 官方卡路里/功率/爬升公式；key 集合与 Neko `submit.rs` 逐字一致（缺 0 / 多 0 已校验）。
- src/submit/flow.py —— _submit_to_server 由 fail-closed 桩改为「4 门 + 47 字段 + OBS + POST」；仍默认 dry-run。
- src/core/cadence_generator.py —— stride 主导 + OU 均值回归；逐点步频一阶自相关 0.81（白噪声下限 0.08）。
  可选「参考锚点」`cadence_anchor_spm`：给定时逐点步频向账号本人历史步频做 50/50 均值回归，
  让输出更像真人；None 时行为不变（向后兼容，现有测试全过）。
- src/submit/selfcheck.py —— `GAIT_MISMATCH` 改 stride 模型典型步频（不再误报）。
- main.py brush —— 新增 --weight/--address/--login/--password；步频模型驱动 10s 桶（ms 时基）。
- src/submit/reference.py —— 参考数据选择：用账号自己的历史「达标」记录做拟人化锚点。
  三种模式：`--ref auto`（默认，自动选最近 N 条达标记录）、`--ref none`（不参考，纯模型）、
  `--ref <rrid,rrid,...>`（手动挑，可挑真实跑的、也可故意不挑之前刷的达标数据）。
  达标判定：`complete==True` 且 reasonList 无未达标项。接口不可用安全回退「不参考」。
- 新增测试：`tests/test_reference.py`（mock client，不发网络请求）。
- 新增测试：`tests/test_submit_gates.py`、`tests/test_cadence_humanlike.py`（合计 112 passed）。

## 六、本地数据与依赖（含完整写入路径）
- 依赖（submit 专用）：`requests`、`cryptography`、`numpy`、`opencv-python-headless`
- 设备指纹 / 台账 / 提交数据落在 ~/.codex007/（Windows: C:\\Users\\Administrator\\.codex007\\）

### 各数据写入的完整路径（本机 Windows）

| 数据 | 文件（绝对路径） | 说明 |
|------|------------------|------|
| 设备指纹 device_id | C:\\Users\\Administrator\\.codex007\\.codex007-device-id（或 .codex007-device-id-<sha8> 按账号） | 首跑随机生成并持久化，同账号恒同，避免 10121 锁号；权限 0600 |
| 提交台账（防重复） | C:\\Users\\Administrator\\.codex007\\submissions\\<uid>.jsonl | 每行一事件：pending/accepted/rejected；仅真实提交时写 |
| 高德 key（仅 Web 轨迹编辑器用，刷入不碰） | D:\\007magic\\DDDHHH\\261120\\CampusRunning\\config\\amap_key.json | main.py set-key / Web 编辑器写入；src/submit/ 全模块零引用 |
| 轨迹预设 | D:\\007magic\\DDDHHH\\261120\\CampusRunning\\config\\tracks\\*.json | campus_default、gzu_south、xiyi_track 等；brush 直接读，零高德 |
| 生成产物（FIT/TCX/ZIP） | D:\\007magic\\DDDHHH\\261120\\CampusRunning\\output\\ | 普通生成命令写；brush dry-run 不落文件 |
| 构建产物 | D:\\007magic\\DDDHHH\\261120\\CampusRunning\\dist\\codex007\\ 与 dist\\codex007-Setup-v3.1.3-win64.exe、dist\\codex007-v3.1.3-win64.zip | PyInstaller + Inno Setup 输出 |
| 桌面日志（Web 日志页读） | D:\\007magic\\DDDHHH\\261120\\CampusRunning\\desktop.log（源码=仓库根；frozen=get_writable_base()） | desktop.py RotatingFileHandler 写；/api/observe/log 读尾部 2000 行 |

> 刷入（main.py brush + src/submit/）全程**零高德 key**、零认证。只有 Web 轨迹编辑器画新轨迹才需 config/amap_key.json；preset track 路线完全不碰它。


## 七、可观测层 + Web 安全（2026-11-28 落地）

### 可观测层（对齐 Neko records / detail / semester / rank / cheatlist，全部只读、脱敏）

- `src/submit/textlog.py` —— 脱敏：`mask`（前后各 4 位+`****`，≤8 全掩码）、`redact_json`
  （递归掩码 `token/password/passToken/access_token/refresh_token/authorization/secret`，键名大小写不敏感）、
  `classify`（√/×/⚠ 归类）、`truncate`（多字节安全）。
- `src/submit/records.py` —— 记录列表 `POST /api/v70230/runnings/records` + 单条详情
  `POST /api/v70260/runnings/get_one_record`（解析 `reasonList` 达标判定）。接口不可用安全返回 []/{}。
- `src/submit/observe.py` —— 学期 `fetch_semester`（v55 recordssummary/semester + v41 getPersonalSemesterInfo）
  + 排行榜 `fetch_rank`（main/history/indoor @ discovery）。不可用 → None/[]。
- `src/submit/gates.py` —— `check_cheatlist`（违规通报名单门，`/api/v78/cheat/cheatlist`）。

CLI 新增只读子命令（`main.py`）：
`records` / `record-info <rrid>` / `semester` / `cheat` / `rank`。全部需 `--login/--password`
（或会话），日志回显先过 `redact_json`。

Web 新增（`web/observe.py` + `web/routes.py` + 面板）：
`/api/observe/{login,logout,records,records/<rrid>,semester,rank,cheat,log}`。
浏览器不能直连协议，登录凭据经前端提交（仅存 localStorage + 服务端进程内会话，不落盘），
之后各端点复用；接口不可用安全降级。前端观察层面板：记录表格（点 rrid 展开详情 √/×）
/ 学期 / 排行 / 违规自查 / 日志（desktop.log 尾部 2000 行，√/×/⚠ 着色，暗色主题）。

### Web 安全加固（默认锁本机）

- `app.py` `load_web_config`：`web_expose=false`（默认）时即便配置写 `0.0.0.0` 也强制回落
  `127.0.0.1`；`web_expose=true` 且非本机才打警告。`app.run(debug=False, ...)`（原 `debug=True`
  可被 Werkzeug 调试器远程开 shell，已关）。
- `web/routes.py` `_install_security`：仅当 `web_expose=true` 启用——每 IP 滑动 1 分钟限流
  （`_RATE_LIMIT_PER_MIN=240`）+ `/api/*` 需 `X-Auth-Token`（缺省随机生成一次写回配置）。
  本机模式不启用，避免误伤桌面端。
- `config/default_settings.json`：`web_host` 默认 `127.0.0.1`；新增 `web_expose: false`、`web_token: ""`。
- `desktop.py`：桌面模式固定绑 `127.0.0.1`（`_DESKTOP_HOST`），忽略配置 host，不对外监听。

测试：`tests/test_observe.py`（textlog/records/observe 离线 mock，不发网络请求）。
合计 127 passed。