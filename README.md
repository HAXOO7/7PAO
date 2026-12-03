<div align="center">
  <img src="assets/readme/icon1024.png" alt="7PAO" width="160">
  <h1>7PAO</h1>
  <p><strong>校园跑数据生成 + 协议级刷入 + 可观测层</strong>（Windows 桌面 App · 黑主题）</p>
  <p>
    <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green"></a>
    <img alt="Python 3.13+" src="https://img.shields.io/badge/Python-3.13%2B-3776AB?logo=python&logoColor=white">
    <img alt="Platform" src="https://img.shields.io/badge/platform-Windows%20x64-blue">
     <img alt="Version" src="https://img.shields.io/badge/version-latest-lightgrey">
  </p>
</div>

---

## 免责声明（请先读完再用）

- 本项目是「运动世界校园」App **私有协议的逆向与学习研究工具**，涉及真实账号登录，请求会真实落到使用方账号。
- 仅供技术交流与自我学习。请严格遵守所在学校与平台的规章制度，**仅可自用，严禁商业代跑与规模化使用**。
- 因使用本工具触发的一切账号风控、封号、成绩作废及后果，**由使用者自行承担**，作者不对任何滥用后果负责。
- 默认行为是安全取向：提交入口默认 dry-run（不真发），登录态不落盘，凭据只走内存。

---

## 项目说明

在 [EmberCollective/CampusRunning](https://github.com/EmberCollective/CampusRunning)（MIT，校园跑数据生成器）基础上，
对齐 NekoSportsWorldTool 谱系（[HAXOO7/runOO7](https://github.com/HAXOO7/runOO7)、[enn777/run](https://github.com/enn777/run)）补齐两块能力：

1. **协议级刷入**：运动世界校园的 NetSecKit 信封 + 极验 v4 本地求解 + 提交体 + OBS 对象存储，移植到 Python。一条命令生成并（可选）提交，默认 dry-run，加 `--submit` 才真发写请求。
2. **可观测层**：跑步记录 / 单条详情（含 `reasonList` 达标判定 √×）/ 学期完成度 / 排行榜 / 违规自查 / 日志，全脱敏（token/password 等键递归打码）。GUI + CLI + Web 三入口。

桌面 App（exe）内置 GUI 与 Web 双面板，默认只监听 `127.0.0.1`，不对外公开；Web 面板是 app 本体的一部分，不是独立发布的网站。

## 功能总览

| 模块 | 入口 | 说明 |
|------|------|------|
| 数据生成 | GUI「生成」/ `daily` `total` `single` | FIT/TCX/ZIP，真实轨迹 + 配速形态 + 拟人化步频；支持"只设开始时间 + 跑多久"自动算结束 |
| 完整报告 | GUI 单条/多日报告 | 总信息 + **每公里分段配速表（官方样式）**，点「详细数据」进逐点层（速度/步频/海拔曲线） |
| 配速 | 每公里配速区间（如 7-9）+ 形态预设（快慢冲/稳态等）+ 随机 | 区间主导，形态在区间内走；填了"总时长"则优先按时长反推，二者可共存 |
| 海拔 | 全局海拔区间手输（如 92-108m），留空自动 | 分段海拔/爬升真实，不再是恒 100m |
| 位置 | 城市 + 经纬度全局配置 | 提交前强校验：城市空 / 城市==冰岛 / 经纬度没填 → 拦截报错；填了经纬度 → 轨迹质心平移过去，坐标与城市一致 |
| 设备信息 | 全局配置 + 预设（Android / iOS iPhone 13 mini 17 等）+ 自定义 | 设备指纹（device_id）按账号隔离持久化，同账号恒同；可识别已登录账号的设备，下拉列表自选 |
| 刷入 | `main.py brush [--submit] [--ref]` | 在线门 + 提交体 + OBS + POST；`--ref auto/none/rrid,...` 手动选参考记录（默认自动选达标记录） |
| 记录查询 | GUI 历史 tab / `main.py records` | 登录账号后直接列出历史跑步记录，自己选一条作参考 |
| 单条详情 | GUI / `main.py record-info <rrid>` | 全字段 + `reasonList` 达标判定 √× |
| 学期 / 排行 | GUI / `main.py semester` `rank` | 学期完成度、日/月榜（服务端未创建学期时显示 0 / 空，属正常） |
| 违规自查 | `main.py cheat` | 通报名单（self=null 表示干净） |
| 日志 | GUI 日志 tab | 全局操作日志（生成/上传/设备/重置都记），操作后自动刷新 |
| 关于 | GUI 关于 tab | 版本号、检查更新、项目链接、联系 QQ |

## 与 Neko 谱系的对齐

逐 key 对齐 `HAXOO7/runOO7`（活）/ `enn777/run`：
- 4 道在线门（cheatlist / policy / daily-cap / valid-window）
- 提交体逐字段对齐 + 10s 分桶（OU 均值回归步频，一阶自相关 0.81）
- OBS 双 key（本地时区 + rrid）
- 官方卡路里 / 功率 / 爬升公式
- device_id 格式、CustomDeviceId 后缀、硬件头对齐 Neko（登录风控可通过）
- 记录 / 详情 / 学期 / 排行榜 / 违规 只读口径

不照搬：Android 壳 / egui UI / 自动更新（架构不兼容）。

## 快速开始（桌面 App）

1. 从 [Releases](https://github.com/HAXOO7/7PAO/releases) 下载 `codex007-Setup-vX-win64.exe` 安装，或解压 `codex007-vX-win64.zip` 直接跑。
2. 生成：只设开始时间 + 距离 + 每公里配速区间（选形态），或填"跑多久"自动算结束。生成后可直接点开完整报告。
3. 上传：登录账号 → 勾选要上传的生成文件 → 点「直接上传」；上传前先过一遍报告确认数据无误。
4. 设备信息：选预设（Android / iOS）或自定义，识别已登录账号设备可从下拉列表直接选。
5. 全局配置：城市 + 经纬度 + 海拔区间 + 设备，一处填好 ABCD 各模式跟随；有「一键恢复默认」。

命令行（高级）：

```bash
# 生成一条数据（不联网）
 python main.py single --date 2026-12-02 --distance 5.0 --pace 7.5 --pace-profile shape --zip
 # 配速形态：shape=前快中慢末冲(默认) / uniform=全程均匀 / even_pace=负分割 / positive=正分割 / random=纯随机

# 刷入自检（默认 dry-run，不发写请求）
python main.py brush --date 2026-12-02 --distance 5.0 --uid <手机号> --ref auto

# 真提交（高风险，需登录 + 自行判断合规）
python main.py brush ... --submit --login <手机号> --password <密码>

# 记录 / 学期 / 排行 / 违规（全只读）
python main.py records --login <手机号> --password <密码>
python main.py semester --login ... --password ...
python main.py rank main --login ... --password ...
python main.py cheat --login ... --password ...
```

构建（源码）：

```powershell
.venv313\python -m PyInstaller campus_running.spec --noconfirm
& "$env:USERPROFILE\AppData\Local\Programs\Inno Setup 6\ISCC.exe" /DMyAppVersion=vX installer.iss
Compress-Archive -Path 'dist\codex007' -DestinationPath 'dist\codex007-vX-win64.zip' -Force
```

## 本地数据写入路径（完整）

| 数据 | 绝对路径 | 说明 |
|------|---------|------|
| 设备指纹 | `C:\Users\<你>\.codex007\.codex007-device-id[-<sha8>]` | 按账号隔离，首跑生成并持久化，同账号恒同，避免锁号 |
| 提交台账 | `C:\Users\<你>\.codex007\submissions\<uid>.jsonl` | 每行一事件 pending/accepted/rejected，仅真实提交时写 |
| 全局配置 | 安装目录 `config/default_settings.json` + `config/device_profile.json` | 城市/经纬度/海拔/设备/配速形态，ABCD 跟随；「一键恢复默认」清回内置值 |
 | 轨迹预设 | `config/tracks/*.json` | `iceland_loop`（默认，雷克雅未克环岛）；brush 直接读 |
| 生成产物 | 安装目录 `output/` | FIT/TCX/ZIP；brush dry-run 不落文件 |
| 日志 | 安装目录 `desktop.log` | GUI 日志 tab 读尾部，全局操作均记录 |
| 构建产物 | `dist/codex007/` + `dist/codex007-Setup-vX-win64.exe` + `.zip` | PyInstaller + Inno Setup |

## 配置建议

- **城市 + 经纬度**：填你所在真实城市的坐标（全局配置里填一次，ABCD 都跟随）。默认占位值「冰岛」会被提交校验拦截，必须改成真实城市。
- **海拔**：填当地真实海拔区间（如 92-108），留空自动按缓坡正弦生成。
- **配速**：每公里区间（如 7-9）+ 形态预设（默认"快慢冲"：开头快、中段稳或慢、末段快一点）；想控制总时长就填"跑多久"，两者可共存。
- **设备**：选预设（Android / iOS iPhone 13 mini 17）或自定义外壳/品牌/机型/系统；识别设备下拉里选之前登录过的设备直接套用指纹。
- **参考记录**：不选则自动参考历史达标记录；有自己真实数据就手动选真实那条，比刷的达标数据好。
- **上传前**：务必点开完整报告，对照官方分段表检查每公里配速/海拔/爬升正常再传。

## 学习价值

本项目可作为以下技术方向的学习参考（代码均在仓库内）：

- 私有 App 协议逆向：NetSecKit 加解密信封、极验 v4 滑块本地求解、47 字段提交体逐 key 对照
- 跑步数据拟真：OU 均值回归步频（自相关 0.81）、10s 分桶、GPS 速度漂移/抖动/偶发尖峰、官方 MET 卡路里/功率/爬升公式
- FIT/TCX 生成：garmin-fit-sdk 写点、步频步幅嵌入、Keep 导入口径
- Web 面板：Flask + Leaflet 离线轨迹编辑、IP 限流、token 防护（默认只 127.0.0.1）
- 桌面打包：PyInstaller onedir + Inno Setup、全局日志、设备指纹按账号 sha8 隔离

 ## 适配平台
 
 - **主适配**：「运动世界校园」App（私有协议逆向 + 极验 + OBS + 提交体均按它实机验证）。
 - **其他平台**：本工具不针对其他校园跑平台验证，行为未保证；如移植请自行测试（协议、登录、提交、OBS 可能全部不同）。
 
## 风险

- 私有协议逆向，请求落到真实账号；异常提交会被服务端计数，累计触发风控会连正常提交一起拦。
- 协议常量是实机经验值，厂商换版本可能全部失效。
- 提交入口默认关闭（dry-run）；登出/多端在线有服务端会话特性，锁号（10121）时需在在线端登出或等超时。

## 联系与许可

- 问题交流 / 学习讨论：QQ **1136069470**
- 许可：MIT。源自 [EmberCollective/CampusRunning](https://github.com/EmberCollective/CampusRunning)（MIT），对齐 NekoSportsWorldTool 谱系（学习研究用途）。
