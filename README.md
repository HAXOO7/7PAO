<div align="center">
  <img src="assets/readme/hero.svg" alt="7PAO —— 校园跑数据生成 + 协议级刷入 + 可观测层" width="100%">
  <p>
    <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green"></a>
    <img alt="Python 3.13+" src="https://img.shields.io/badge/Python-3.13%2B-3776AB?logo=python&logoColor=white">
    <img alt="运动世界校园" src="https://img.shields.io/badge/platform-运动世界校园-3B5BD7">
  </p>
</div>

> **免责声明**：本项目为「运动世界校园」App 私有协议的逆向与学习研究工具，请求会真实落到使用方账号。
> 仅供技术交流与自我学习，请严格遵守所在学校与平台的规章制度；
> 仅可自用，严禁商业代跑与规模化使用。因使用本工具触发的一切账号风控、封号及后果，由使用者自行承担。
> 作者不对任何滥用后果负责。

## 7PAO

在 [EmberCollective/CampusRunning](https://github.com/EmberCollective/CampusRunning)（MIT，校园跑数据生成器）基础上，
对齐 NekoSportsWorldTool 谱系（HAXOO7/runOO7、enn777/run）补齐两块能力：

1. **协议级刷入**：把运动世界校园的 NetSecKit 4.2.4 信封 + 极验 v4 本地求解 + 47 字段提交体
   + OBS 对象存储 移植到 Python，`main.py brush` 一条命令生成并（可选）提交。默认 dry-run，
   加 `--submit` 才真发写请求。
2. **可观测层**：跑步记录 / 单条详情（含 `reasonList` 达标判定 √×）/ 学期完成度 / 排行榜 /
   违规自查 / 日志尾读，全脱敏（token/password 等键递归打码）。CLI + Web 双入口。

## 功能总览

| 模块 | 命令 / 入口 | 说明 |
|------|-----------|------|
| 数据生成 | `daily` / `total` / `single` / `dates`(Web) | 出 FIT/TCX 文件，真实轨迹 + 配速 + stride 拟人化步频；`--zip` 统一打包 |
| 刷入 | `main.py brush [--submit] [--ref auto/none/rrid,...]` | 4 道在线门 + 47 字段 + OBS + POST；`--ref` 选参考记录 |
| 记录查询 | `main.py records` | 记录列表，供挑 `--ref` |
| 单条详情 | `main.py record-info <rrid>` | 全字段 + `reasonList` 达标判定 √× |
| 学期 | `main.py semester` | 学期完成度（有效次数 / 里程） |
| 排行 | `main.py rank main/history/indoor` | 日/月榜、个人/班级/院系 |
| 违规自查 | `main.py cheat` | 通报名单（self=null 干净） |
| Web 观察层 | 主页「观察层」面板 | 记录 / 学期 / 排行 / 违规 / 日志 5 tab，顶栏登录 |
| Web 安全 | `web_expose` / `web_token` | 默认锁 `127.0.0.1`、`debug=False`；对外公开才套 token+限流 |

## 与 Neko 谱系的对齐

逐 key 对齐 `HAXOO7/runOO7`（活）/ `enn777/run`：
- 4 道在线门（cheatlist / policy / daily-cap / valid-window）
- 43-key 提交体 + 10s 分桶（OU 均值回归步频，一阶自相关 0.81）
- OBS 双 key（本地时区 + rrid）
- 官方卡路里 / 功率 / 爬升公式
- 记录 / 详情 / 学期 / 排行榜 / 违规 只读口径

不照搬：Android 壳 / egui UI / 自动更新（架构不兼容）。

## 快速开始

```bash
# 生成一条数据（不联网）
python main.py single --date 2026-11-27 --distance 3 --pace 8 --zip

# 刷入自检（默认 dry-run，不发写请求）
python main.py brush --date 2026-11-27 --distance 3 --uid <手机号> --ref auto

# 真提交（高风险，需登录 + 自行判断合规）
python main.py brush ... --submit --login <手机号> --password <密码>

# 记录 / 学期 / 排行 / 违规（全只读）
python main.py records --login <手机号> --password <密码>
python main.py semester --login ... --password ...
python main.py rank main --login ... --password ...
python main.py cheat --login ... --password ...

# Web 界面（默认 127.0.0.1:5000）
python app.py
```

构建与安装：
- `python -m PyInstaller campus_running.spec --noconfirm` → `dist/codex007/`（GUI + CLI 双入口）
- `ISCC /DMyAppVersion=v3.1.3 installer.iss` → `dist/codex007-Setup-v3.1.3-win64.exe`
- `Compress-Archive dist\codex007 → dist\codex007-v3.1.3-win64.zip`

## 本地数据写入路径（完整）

| 数据 | 绝对路径 | 说明 |
|------|---------|------|
| 设备指纹 | `C:\\Users\\<你>\\.codex007\\.codex007-device-id[-<sha8>]` | 按账号隔离，0600 |
| 提交台账 | `C:\\Users\\<你>\\.codex007\\submissions\\<uid>.jsonl` | 仅真提交时写 |
| 高德 key | `config/amap_key.json` | 仅 Web 轨迹编辑器用，刷入不碰 |
| 轨迹预设 | `config/tracks/*.json` | brush 直接读，零高德 |
| 生成产物 | `output/` | 普通生成命令写 |
| 桌面日志 | `desktop.log`（源码=仓库根；frozen=exe 旁） | `/api/observe/log` 读尾部 2000 行 |
| 构建产物 | `dist/codex007*` + `dist/codex007-Setup-v3.1.3-win64.exe` + `.zip` | PyInstaller + Inno |

## 风险
- 私有协议逆向，请求落到真实账号；异常提交会被服务端计数，累计触发风控会连正常提交一起拦。
- 协议常量是实机经验值，厂商换版本可能全部失效。
- 提交入口默认关闭；异常提交会被服务端计数。

## 许可
MIT。源自 [EmberCollective/CampusRunning](https://github.com/EmberCollective/CampusRunning)（MIT），
对齐 NekoSportsWorldTool 谱系（学习研究用途）。
