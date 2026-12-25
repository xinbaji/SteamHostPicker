<div align="center">

# SteamHostPicker

**Steam / GitHub / Docker / GOG / Ubisoft 自动 hosts 优选 + 本地反代 + 本地仪表盘**

一个脚本，搞定 Steam 商店、社区、创意工坊与 GitHub 的访问优化，加速项可随时开关。

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%7C%2011-0078D4?logo=windows&logoColor=white)](#)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/xinbaji/SteamHostPicker?include_prereleases&sort=semver)](https://github.com/xinbaji/SteamHostPicker/releases)

[功能特性](#功能特性) · [工作原理](#工作原理) · [快速开始](#快速开始) · [本地仪表盘](#本地仪表盘) · [配置说明](#配置说明) · [常见问题](#常见问题)

</div>

![SteamHostPicker 仪表盘](docs/dashboard.png)

---

## 功能特性

- **自动获取最新可用 IP**：系统 DNS + 阿里 / 腾讯 DoH（防污染）+ 公开 hosts 仓库（SteamHostSync、GitHub520），直连 `raw.githubusercontent.com` 拉取（失败回退 jsdelivr），带 6 小时本地缓存；所有加速分组（含 Docker / GOG / Ubisoft）走同一套候选来源与选优流程
- **测速选优**：候选查询、TCP 探测、HTTPS 校验全部并发执行；TCP 按 IP 去重后 3 次探测（至少成功 2 次、取中位延迟），再对每个域名的全部候选并发做 HTTPS HEAD 实测（必须收到 HTTP 响应）；全部异常时重查 DNS/DoH 再测一轮，仍无则沿用历史 IP，不会删除已有 hosts 条目
- **加速开关（分组管理）**：Steam、GitHub、Docker、GOG、Ubisoft 五组独立开关，默认 Steam / GitHub 开启，Docker / GOG / Ubisoft 关闭；开启时**只对该分组新增域名测速调优**，关闭即只从 hosts 移除，不动其他分组
- **Steam 社区 / 创意工坊 / 商店本地反代**：解决 `steamcommunity.com` 与 `store.steampowered.com` 的 SNI 阻断，本地终止 TLS 后以「无 SNI + Host 头」直连 Akamai 上游；上游多 IP 池 + 并发竞速，响应体流式转发（低内存、低延迟）
- **Docker 加速**：全部走 hosts 优选（不经过本地反代）；`hub.docker.com`、`docs.docker.com`、`login.docker.com` 带可用种子 IP，其余域名按实测结果写入
- **GitHub 及分域名优选**：`github.com`、`api.github.com`、`gist.github.com`、`codeload.github.com`、`avatars` / `objects` / `raw` 等 40 个域名统一优选；`raw.githubusercontent.com` 同属 SNI 阻断，自动接入反代
- **安全写入 hosts**：以标记块管理（`# >>> SteamTool BEGIN`），改动前自动备份（仅保留最近 20 份），内容未变化不写盘，不触碰其他条目
- **本地仪表盘**：浅色专业风格、单文件零依赖；连接状态、测速结果、配置、日志一屏查看；加速开关、自动调优开关、可编辑设置（超时 / 并发 / 刷新间隔 / 仪表盘端口 / 自定义访问域名）、重新调优、重启服务、关闭服务、一键打开备份与日志文件夹
- **异常自动调优**：连接检测发现某项异常时，自动只对对应域名重新调优（hosts 域名重新测速选优，反代域名重新探测上游），单域名 45 秒冷却；可在仪表盘开关，默认开启
- **开机自启 & 定时刷新**：计划任务最高权限运行（不弹 UAC），按设定间隔自动重新调优（修改间隔立即生效）；启动时先检查 443 / 仪表盘端口——被本项目旧实例占用会自动结束旧进程后接管，被其他程序占用则提示退出；随后先监听端口，再在后台测速更新 hosts
- **启动打开仪表盘**：启动时会自动用默认浏览器打开仪表盘页面（默认开启，可在配置中关闭「启动打开仪表盘」开关；内部重启服务不会重复弹页面）
- **自定义访问域名**：仪表盘监听地址固定 `127.0.0.1`，端口可改；可填写自定义域名（如 `steamhost.com`），自动写入 hosts 指向 `127.0.0.1`，访问 `http://steamhost.com:<端口>` 即直达仪表盘
- **开箱即用**：内置 openssl（`bin/openssl/`），不依赖 PyYAML、不依赖系统安装 Git 或 OpenSSL；提供 `start.cmd` 与 `dashboard.cmd` 两个双击脚本
- **自签 CA**：仅用于本地反代域名，私钥在本机生成、不入库

## 工作原理

```mermaid
flowchart LR
    S[Steam 客户端] -->|hosts: steamcommunity.com → 127.0.0.1| P[本地反代 127.0.0.1:443]
    P -->|无 SNI + Host 头| A[Akamai / GitHub 上游]
    S -->|hosts: 优选 IP| B[Steam API / CDN]
    S -->|hosts: 优选 IP| C[GitHub / Docker / GOG / Ubisoft]
    T[测速选优] -->|启动 / 定时 / 手动| H[hosts 标记块]
```

**为什么社区不能只改 hosts？**

`steamcommunity.com` 被中间网络按 TLS 握手里的明文 **SNI** 关键字阻断：只要握手包中写着该域名，连接就会被重置，指向任何 IP 都一样。`store.steampowered.com` 在部分网络下同样会出现 SNI 握手被干扰、单个 Akamai 节点时好时坏的情况。所以本项目分两条路：

| 域名 | 方式 | 原因 |
|---|---|---|
| Steam API / CDN、GitHub / Docker / GOG / Ubisoft 各分域名 | hosts 写优选 IP | 没有被 SNI 阻断，只受节点质量影响 |
| `steamcommunity.com`、`store.steampowered.com`、`raw.githubusercontent.com` | hosts 指向 `127.0.0.1`，由本地反代转发 | 被 SNI 阻断或节点不稳定，需要反代在本地终止 TLS 后重发请求 |

反代向上游发起连接时**不发送 SNI**、只带 `Host` 请求头，上游按 Host 路由，实测返回正常。本地自签 CA 仅用于为这些域名签发服务器证书。

## 快速开始

**环境要求**

- Windows 10 / 11
- Python 3.10+（仅此一项依赖，其余全部内置）

**方式一：下载 Release（推荐）**

从 [Releases](https://github.com/xinbaji/SteamHostPicker/releases) 下载单文件 `SteamHostPicker.exe`（或源码包 `SteamHostPicker-v1.0.0.zip`）：

1. 把 `SteamHostPicker.exe` 放到一个可写目录（如 `D:\Tools\SteamHostPicker\`），双击运行；首次会弹 UAC 请求管理员权限
2. 程序会在 exe 同目录生成 `config.json`、`certs/`、`logs/`、`hosts_backup/`，写入 hosts、注册开机自启、启动反代与仪表盘
3. 浏览器打开 **http://127.0.0.1:8765**（或命令行运行 `SteamHostPicker.exe --open`）
4. 重启一次 Steam 客户端使 hosts 生效

> 单文件 exe 已内置 Python 运行时、`dashboard.html` 与 openssl，无需安装 Python、Git 或 OpenSSL；首次运行会把 `dashboard.html` 与 `bin/openssl/` 释放到 exe 同目录，已存在则直接复用。

**方式二：克隆仓库 / 源码运行**

```bash
git clone https://github.com/xinbaji/SteamHostPicker.git
cd SteamHostPicker
python steam_tool.py --once   # 首次：测速选优写 hosts + 注册开机自启（会弹 UAC）
python steam_tool.py          # 启动反代与仪表盘（常驻）
```

启动后打开 **http://127.0.0.1:8765** 进入仪表盘（或双击 `dashboard.cmd`）。

> 写入 hosts 与注册计划任务需要管理员权限，脚本会自动请求提权（弹一次 UAC）；反代与仪表盘本身不需要管理员。

**自行构建单文件 exe**

```bash
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --noconsole --name SteamHostPicker ^
  --add-data "dashboard.html;." --add-data "bin/openssl;bin/openssl" steam_tool.py
```

推送 `v*` 标签时，GitHub Actions（`.github/workflows/release.yml`）会自动构建 exe、做冒烟测试并发布 Release。

**双击脚本**

| 文件 | 作用 |
|---|---|
| `start.cmd` | 用 `python` 运行 `steam_tool.py`（默认参数：更新 hosts 后常驻；可附加 `--once`、`--dry-run` 等参数） |
| `dashboard.cmd` | 读取 `config.json` 里的仪表盘地址并在默认浏览器打开（默认 `http://127.0.0.1:8765/`） |

## 命令行

```
python steam_tool.py [参数]
```

| 参数 | 说明 |
|---|---|
| 无 | 更新 hosts 后常驻运行（反代 + 仪表盘） |
| `--once` | 只更新 hosts 并设置开机自启，不常驻 |
| `--dry-run` | 只测速并打印优选结果，不修改任何系统设置 |
| `--status` | 查看当前状态（配置、监听、hosts 标记块、计划任务、CA） |
| `--open` | 打开仪表盘页面（按 config.json 中的地址） |
| `--no-hosts` | 本次跳过 hosts 更新 |
| `--no-proxy` | 本次不启动反代 |
| `--no-elevate` | 不自动请求管理员权限 |
| `--no-browser` | 启动时不自动打开仪表盘页面 |
| `--daemon` | 守护模式（计划任务使用） |

## 本地仪表盘

访问 **http://127.0.0.1:8765**（监听地址固定 `127.0.0.1`，端口与自定义访问域名可在配置中修改）：

- **概览卡片**：反代服务状态（端口 / PID / 运行时长）、开机自启、本地 CA、hosts 条目数、上次调优时间
- **加速开关**：Steam / GitHub / Docker / GOG / Ubisoft 五组独立开关；开启时只对该分组新增域名测速调优并写入 hosts，关闭即只移除该分组；各分组域名列表在开关下方展开查看
- **连接状态**：Steam 社区、Steam 创意工坊、Steam 商店、GitHub、`raw.githubusercontent.com` 五项固定检测；开启 Docker / GOG / Ubisoft 后自动追加对应状态卡片（Docker Hub / GOG / Ubisoft）
- **测速结果**：全部 hosts 条目（域名 / IP / 延迟 / 分组），可按分组筛选；切换到「反代」筛选时同时展示反代上游节点与专用上游 IP
- **配置**：
  - 上方：反代监听地址、开机自启开关、自动调优开关（默认开）
  - 可编辑项：单次超时、并发数、定时刷新间隔、仪表盘端口、自定义访问域名（如 `steamhost.com`，自动写入 hosts 指向 `127.0.0.1`）
  - 保存设置同行右侧：打开备份文件夹、打开日志文件夹按钮
- **日志**：最近 200 行日志，按级别着色
- **操作**：重新调优（重新测速选优并写 hosts）、重启服务、关闭服务（退出本地反代并结束进程）、刷新

相关接口：

| 接口 | 说明 |
|---|---|
| `GET /api/status` | 状态、配置、连接检测、测速结果、调优进度、目录路径 |
| `GET /api/logs?tail=200` | 日志尾部 |
| `POST /api/retune` | 全量调优；可选 JSON 体 `{"domain": "github.com"}` 只调优单个域名 |
| `POST /api/settings` | 更新 `timeout`、`concurrency`、`refresh_hours`、`dashboard_port`、`dashboard_alias` |
| `POST /api/acceleration` | `{"group": "docker", "enabled": true}` 开关某个加速分组（开启仅调优该分组，关闭仅移除） |
| `POST /api/autostart` | `{"enabled": true}` 开关开机自启 |
| `POST /api/auto-retune` | `{"enabled": true}` 开关异常自动调优 |
| `POST /api/open-dashboard` | `{"enabled": true}` 开关启动时自动打开仪表盘 |
| `POST /api/open-folder` | `{"target": "backup" \| "logs"}` 在资源管理器打开备份 / 日志目录 |
| `POST /api/restart` | 重启服务（约 1 到 2 秒） |
| `POST /api/shutdown` | 关闭服务，退出本地反代并结束进程 |

页面为单文件、零外部依赖、系统字体，每 4 秒轮询一次，标签页不可见时自动暂停。

## 配置说明

所有配置与最近一次调优记录合并保存在 `config.json`（首次运行自动生成，不入库）。常用项：

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `autostart` | `true` | 开机自启开关（登录时由计划任务启动） |
| `auto_retune` | `true` | 连接检测异常时自动对对应域名重新调优 |
| `open_dashboard` | `true` | 启动时自动用默认浏览器打开仪表盘（可在仪表盘配置区关闭） |
| `proxy.enabled` | `true` | 是否启用本地反代 |
| `proxy.listen_host` / `listen_port` | `127.0.0.1` / `443` | 反代监听地址。端口需保持 `443`：客户端只连 443，改了无法接管 |
| `proxy.community_hosts` | `steamcommunity.com`、`www.steamcommunity.com`、`raw.githubusercontent.com`、`store.steampowered.com` | 走本地反代的域名 |
| `proxy.upstream_ips` | 6 个 Akamai 节点 | 社区反代上游池 |
| `proxy.extra_hosts` | `raw.githubusercontent.com` → 4 个 GitHub IP；`store.steampowered.com` → 8 个 Akamai IP | 按域名指定专属上游池（并发竞速，自动刷新候选） |
| `hosts.sources` | `doh` / `system_dns` / `github_hosts` | 候选 IP 来源开关 |
| `hosts.timeout` | `1.2` | 单次探测超时（秒），仪表盘可改 |
| `hosts.concurrency` | `64` | 并发数（DNS 查询 / TCP 探测 / HTTPS 校验），仪表盘可改（1 ~ 64） |
| `hosts.refresh_hours` | `6` | 定时刷新间隔（小时，`0` 关闭），仪表盘可改 |
| `hosts.backup_dir` | `hosts_backup` | hosts 修改前备份目录（仪表盘「基本」显示完整路径并可打开） |
| `acceleration.steam.enabled` | `true` | Steam 加速（16 个域名） |
| `acceleration.github.enabled` | `true` | GitHub 加速（40 个域名） |
| `acceleration.docker.enabled` | `false` | Docker 加速（8 个域名） |
| `acceleration.gog.enabled` | `false` | GOG 加速（8 个域名） |
| `acceleration.ubisoft.enabled` | `false` | Ubisoft 加速（2 个域名） |
| `dashboard.enabled` / `host` / `port` | `true` / `127.0.0.1` / `8765` | 仪表盘开关、监听地址（固定 `127.0.0.1`）与端口（可改，重启生效） |
| `dashboard.alias` | `""` | 自定义访问域名（如 `steamhost.com`），自动写入 hosts 指向 `127.0.0.1` |
| `log_file` | `logs/steamhostpicker.log` | 日志文件路径 |
| `state` | 自动维护 | 最近一次调优结果（`updated_at` / `chosen` / `entries`） |

每个加速分组还包含 `domains`（参与优选的域名列表）与 `urls`（该分组的 hosts 数据源地址），可按需增删。

修改配置后：重启服务（仪表盘按钮或重新运行 `python steam_tool.py`）即可生效；仪表盘上的开关与设置项保存后立即写入 `config.json`。

## 目录结构

```
SteamHostPicker/
├── steam_tool.py      # 主程序：优选 / 反代 / 加速开关 / 仪表盘 / 自启
├── dashboard.html     # 仪表盘前端（单文件、零依赖）
├── bin/
│   └── openssl/       # 内置 openssl.exe、依赖 DLL 与 openssl.cnf（生成证书用，无需系统安装）
├── .github/
│   └── workflows/
│       └── release.yml # 推送 v* 标签时自动构建 exe 并发布 Release
├── start.cmd          # 双击启动脚本（源码方式）
├── dashboard.cmd      # 双击打开仪表盘（源码方式）
├── docs/
│   └── dashboard.png  # 仪表盘截图
├── README.md
├── LICENSE
└── .gitignore
```

运行时自动生成（已加入 `.gitignore`，不随仓库分发）：

```
config.json     # 配置与最近一次调优记录（仪表盘与命令行共用）
certs/          # 自签 CA 与服务器证书（首次运行生成）
logs/           # 日志
cache/          # 数据源本地缓存（6 小时 TTL）
hosts_backup/   # hosts 修改前备份
```

## 常见问题

<details>
<summary><b>Steam 社区还是打不开？</b></summary>

先看仪表盘「连接状态」里 Steam 社区是否为正常。若异常：

1. 确认服务在运行（反代服务卡片显示运行中，端口 443）
2. 确认 hosts 中 `steamcommunity.com` 指向 `127.0.0.1`（hosts 条目应包含 4 条反代记录）
3. 确认本地 CA 已受信任（概览卡片「本地 CA 已信任」）
4. 完全退出 Steam（托盘右键退出）后重新打开
</details>

<details>
<summary><b>为什么不再出现 api.github.com 403 rate limit exceeded？</b></summary>

hosts 源改为直连 `raw.githubusercontent.com` 拉取，失败时才回退 jsdelivr，不再请求带匿名限额的 `api.github.com`；仅当所有源都失败时日志才记一条「所有镜像不可用」，单个源偶发 5xx 会自动重试一次并静默切换。
</details>

<details>
<summary><b>反代端口可以自定义吗？</b></summary>

配置里有 `proxy.listen_port`，但实际必须保持 `443`：客户端访问这些域名固定连 443，改端口后 hosts 指向 `127.0.0.1` 会连不上。如果 443 被其他程序占用，请先关闭占用者（`netstat -ano | findstr :443`）。
</details>

<details>
<summary><b>仪表盘地址可以改吗？</b></summary>

可以改端口和自定义访问域名。监听地址固定 `127.0.0.1` 不对外开放；在仪表盘「配置」里修改端口（重启服务后生效）或填写自定义域名（如 `steamhost.com`，自动写入 hosts 指向 `127.0.0.1`，立即生效），之后访问 `http://steamhost.com:<端口>` 即可。`dashboard.cmd` 会自动读取最新地址。
</details>

<details>
<summary><b>如何完全卸载？</b></summary>

1. 在仪表盘关闭「开机自启」，或执行 `schtasks /Delete /TN SteamCommunityTool /F`
2. 删除 hosts 中 `# >>> SteamTool BEGIN` 到 `# <<< SteamTool END <<<` 之间的内容，执行 `ipconfig /flushdns`
3. 删除受信任根证书中的 `SteamCommunity Local Proxy CA`（`certmgr.msc` → 受信任的根证书颁发机构 → 证书）
4. 删除项目目录
</details>

<details>
<summary><b>测速结果多久更新一次？</b></summary>

每次启动、按 `refresh_hours` 定时、以及仪表盘点击「重新调优」时更新。旧 IP 失效时会自动沿用上次可用节点，并对缺失域名做多轮 DoH 补测。
</details>

<details>
<summary><b>数据源来自哪里？</b></summary>

候选 IP 来自：系统 DNS（直连 223.5.5.5 / 119.29.29.29 / 114.114.114.114 / 8.8.8.8）、阿里云 DoH（`dns.alidns.com`）、腾讯 DoH（`doh.pub`）、[SteamHostSync](https://github.com/Clov614/SteamHostSync)（直连 raw，失败回退 jsdelivr）、[GitHub520](https://github.com/521xueweihan/GitHub520)（直连 raw，失败回退 jsdelivr）。所有加速分组（Steam、GitHub、Docker、GOG、Ubisoft）都走同一套候选与测速流程，优选结果完全由本机实测决定。
</details>

## 安全与隐私

- 自签 CA 私钥仅在本机 `certs/` 目录生成，不进入仓库
- 该 CA 只用于为反代域名签发服务器证书，不会被其他程序使用
- 程序不收集、不上传任何数据；仅向上述公开数据源与目标站点发起请求

## 致谢

- [SteamHostSync](https://github.com/Clov614/SteamHostSync) 提供 Steam / GitHub / Docker / GOG / Ubisoft hosts 候选
- [GitHub520](https://github.com/521xueweihan/GitHub520) 提供 GitHub hosts 候选
- 阿里云 / 腾讯云提供的公共 DoH 服务
- [OpenSSL](https://www.openssl.org/)（内置二进制，Apache-2.0 许可）

## 免责声明

本项目仅供学习与个人网络优化使用。hosts 数据来自第三方公开仓库，节点可用性随网络环境与时间变化。请遵守所在地区的法律法规。

## License

[MIT](LICENSE) © 2026 xinbaji
