<div align="center">

# SteamHostPicker

**Steam / GitHub 自动 hosts 优选 + 社区本地反代 + 本地仪表盘**

一个脚本，搞定 Steam 商店、社区、创意工坊与 GitHub 的访问优化。

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%7C%2011-0078D4?logo=windows&logoColor=white)](#)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/xinbaji/SteamHostPicker?include_prereleases&sort=semver)](https://github.com/xinbaji/SteamHostPicker/releases)

[功能特性](#功能特性) · [工作原理](#工作原理) · [快速开始](#快速开始) · [本地仪表盘](#本地仪表盘) · [配置说明](#配置说明) · [常见问题](#常见问题)

</div>

![SteamHostPicker 仪表盘](docs/dashboard.png)

---

## 功能特性

- **自动获取最新可用 IP**：系统 DNS + 阿里 / 腾讯 DoH（防污染）+ 公开 hosts 仓库（SteamHostSync、GitHub520），带本地缓存与镜像回退，数据源限流或不可达时自动降级
- **测速选优**：对每个候选 IP 做 3 次 TCP 443 探测（至少成功 2 次，取中位数），再对前 3 名做 TLS 证书校验，为每个域名挑出延迟最低的可用节点
- **Steam 社区 / 创意工坊 / 商店本地反代**：解决 `steamcommunity.com` 与 `store.steampowered.com` 的 SNI 阻断，本地终止 TLS 后以「无 SNI + Host 头」直连 Akamai 上游；上游多 IP 池 + 并发竞速（优先上次可用节点，失败时其余节点并行竞争），单节点失效自动切换
- **GitHub 及分域名优选**：`github.com`、`api.github.com`、`gist.github.com`、`codeload.github.com`、`avatars` / `objects` / `raw` 等 39 个域名统一优选；`raw.githubusercontent.com` 同属 SNI 阻断，自动接入反代
- **安全写入 hosts**：以标记块管理（`# >>> SteamTool BEGIN`），改动前自动备份到 `hosts_backup/`，不触碰其他条目
- **本地仪表盘**：连接状态、测速结果、配置项、日志一屏查看，支持按钮触发「重新调优 / 重启服务 / 开关开机自启」
- **异常自动调优**：连接检测发现某项异常时，自动只对对应域名重新调优（hosts 域名重新测速选优，反代域名重新探测上游），单域名 90 秒冷却避免反复触发
- **开机自启 & 定时刷新**：计划任务最高权限运行（不弹 UAC），每 6 小时自动重新调优
- **自签 CA**：仅用于本地反代域名，私钥在本机生成、不入库

## 工作原理

```mermaid
flowchart LR
    S[Steam 客户端] -->|hosts: steamcommunity.com → 127.0.0.1| P[本地反代 127.0.0.1:443]
    P -->|无 SNI + Host 头| A[Akamai / GitHub 上游]
    S -->|hosts: 优选 IP| B[Steam API / CDN]
    S -->|hosts: 优选 IP| C[GitHub 及分域名]
    T[测速选优] -->|启动 / 每 6 小时 / 手动| H[hosts 标记块]
```

**为什么社区不能只改 hosts？**

`steamcommunity.com` 被中间网络按 TLS 握手里的明文 **SNI** 关键字阻断：只要握手包中写着该域名，连接就会被重置，指向任何 IP 都一样。所以本项目分两条路：

| 域名 | 方式 | 原因 |
|---|---|---|
| Steam API / CDN、GitHub 各分域名 | hosts 写优选 IP | 没有被 SNI 阻断，只受节点质量影响 |
| `steamcommunity.com`、`store.steampowered.com`、`raw.githubusercontent.com` | hosts 指向 `127.0.0.1`，由本地反代转发 | 被 SNI 阻断或节点不稳定，需要反代在本地终止 TLS 后重发请求 |

反代向上游发起连接时**不发送 SNI**、只带 `Host` 请求头，上游按 Host 路由，实测返回正常。本地自签 CA 仅用于为这些域名签发服务器证书。

## 快速开始

**环境要求**

- Windows 10 / 11
- Python 3.10+
- `PyYAML`（`pip install pyyaml`）
- `openssl`（仅首次生成证书时使用；Git for Windows 自带，脚本会自动查找 PATH 或 Git 安装目录）

**方式一：克隆仓库**

```bash
git clone https://github.com/xinbaji/SteamHostPicker.git
cd SteamHostPicker
pip install pyyaml
python steam_tool.py --once   # 首次：测速选优写 hosts + 注册开机自启（会弹 UAC）
python steam_tool.py          # 启动反代与仪表盘（常驻）
```

**方式二：下载 Release**

从 [Releases](https://github.com/xinbaji/SteamHostPicker/releases) 下载 `SteamHostPicker-v1.0.0.zip`，解压后执行同样的两条命令即可。

启动后打开 **http://127.0.0.1:8765** 进入仪表盘。Steam 客户端重启一次使 hosts 生效。

> 写入 hosts 与注册计划任务需要管理员权限，脚本会自动请求提权（弹一次 UAC）；反代与仪表盘本身不需要管理员。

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
| `--no-hosts` | 本次跳过 hosts 更新 |
| `--no-proxy` | 本次不启动反代 |
| `--no-elevate` | 不自动请求管理员权限 |
| `--daemon` | 守护模式（计划任务使用） |

## 本地仪表盘

访问 **http://127.0.0.1:8765**（仅本机可访问）：

- **概览卡片**：反代服务状态（端口 / PID / 运行时长）、开机自启、本地 CA、hosts 条目数、上次调优时间
- **连接状态**：Steam 社区、Steam 创意工坊、Steam 商店、GitHub、`raw.githubusercontent.com` 五项实时探测（状态 / HTTP 码 / 延迟）
- **测速结果**：全部 hosts 条目（域名 / IP / 延迟 / 分组），可按 全部 / Steam / GitHub / 反代 筛选
- **配置**：`config.yaml` 全部配置项可视化，开机自启可直接开关
- **日志**：最近 200 行日志，按级别着色
- **操作**：重新调优（重新测速选优并写 hosts）、重启服务、刷新

接口 `POST /api/retune` 支持可选 JSON 体 `{"domain": "store.steampowered.com"}`，只对单个域名重新调优（仪表盘自动调优走的同一套逻辑）。

页面为单文件、零外部依赖、系统字体，每 4 秒轮询一次，标签页不可见时自动暂停。

## 配置说明

所有配置集中在 `config.yaml`，常用项：

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `autostart` | `true` | 开机自启开关（登录时由计划任务启动） |
| `auto_retune` | `true` | 连接检测异常时自动对对应域名重新调优 |
| `proxy.enabled` | `true` | 是否启用本地反代 |
| `proxy.listen_host` / `listen_port` | `127.0.0.1` / `443` | 反代监听地址，需保持 443 才能接管域名 |
| `proxy.community_hosts` | `steamcommunity.com`、`www.steamcommunity.com`、`raw.githubusercontent.com`、`store.steampowered.com` | 走本地反代的域名 |
| `proxy.upstream_ips` | 6 个 Akamai 节点 | 社区反代上游池，按顺序尝试 |
| `proxy.extra_hosts` | `raw.githubusercontent.com` → 4 个 GitHub IP；`store.steampowered.com` → 8 个 Akamai IP | 按域名指定专属上游池（并发竞速，自动刷新候选） |
| `hosts.enabled` | `true` | 是否自动优选 Steam hosts |
| `hosts.domains` | 16 个域名 | 参与测速优选的 Steam 域名 |
| `hosts.sources` | `doh` / `system_dns` / `github_hosts` | 候选 IP 来源开关 |
| `hosts.timeout` / `concurrency` | `1.2` / `16` | 单次探测超时（秒）/ 并发数 |
| `hosts.refresh_hours` | `6` | 定时刷新间隔（小时，`0` 关闭） |
| `github.enabled` | `true` | 是否优选 GitHub 及分域名 |
| `github.domains` | 39 个域名 | 参与测速优选的 GitHub 域名 |
| `github.sources` | `doh` / `system_dns` / `github520` | 候选 IP 来源开关 |
| `dashboard.enabled` / `host` / `port` | `true` / `127.0.0.1` / `8765` | 仪表盘开关与端口 |
| `log_file` | `logs/steam_tool.log` | 日志文件路径 |

修改配置后：重启服务（仪表盘按钮或重新运行 `python steam_tool.py`）即可生效；`autostart` 也可直接在仪表盘上切换。

## 目录结构

```
SteamHostPicker/
├── steam_tool.py      # 主程序：优选 / 反代 / 仪表盘 / 自启
├── dashboard.html     # 仪表盘前端（单文件、零依赖）
├── config.yaml        # 配置文件
├── docs/
│   └── dashboard.png  # 仪表盘截图
├── README.md
├── LICENSE
└── .gitignore
```

运行时自动生成（已加入 `.gitignore`，不随仓库分发）：

```
certs/          # 自签 CA 与服务器证书（首次运行生成）
logs/           # 日志
cache/          # 数据源本地缓存（6 小时 TTL）
hosts_backup/   # hosts 修改前备份
state.json      # 最近一次调优结果（仪表盘读取）
```

## 常见问题

<details>
<summary><b>Steam 社区还是打不开？</b></summary>

先看仪表盘「连接状态」里 Steam 社区是否为正常。若异常：

1. 确认服务在运行（反代服务卡片显示运行中，端口 443）
2. 确认 hosts 中 `steamcommunity.com` 指向 `127.0.0.1`（仪表盘 hosts 条目数应包含 3 条反代记录）
3. 确认本地 CA 已受信任（概览卡片「本地 CA 已信任」）
4. 完全退出 Steam（托盘右键退出）后重新打开
</details>

<details>
<summary><b>为什么日志里有 api.github.com 403 rate limit exceeded？</b></summary>

`api.github.com` 是 SteamHostSync 数据源的备用地址，未认证请求每小时限额 60 次。主源是 fastly.jsdelivr 镜像，且带 6 小时本地缓存，这条提示不影响实际结果。
</details>

<details>
<summary><b>端口 443 被占用怎么办？</b></summary>

反代需要接管 `steamcommunity.com:443` 的流量，监听端口需保持 443。请先找出占用 443 的程序（如其他本地代理或 Web 服务）并关闭后重启服务。查看占用：`netstat -ano | findstr :443`。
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

每次启动、每 `refresh_hours`（默认 6 小时）、以及仪表盘点击「重新调优」时更新。旧 IP 失效时会自动沿用上次可用节点，并对缺失域名做多轮 DoH 补测。
</details>

<details>
<summary><b>数据源来自哪里？</b></summary>

候选 IP 来自：系统 DNS、阿里云 DoH（`dns.alidns.com`）、腾讯 DoH（`doh.pub`）、[SteamHostSync](https://github.com/Clov614/SteamHostSync)（经 jsdelivr 镜像）、[GitHub520](https://github.com/521xueweihan/GitHub520)（经 `raw.hellogithub.com`）。优选结果完全由本机实测决定。
</details>

## 安全与隐私

- 自签 CA 私钥仅在本机 `certs/` 目录生成，不进入仓库
- 该 CA 只用于为反代域名签发服务器证书，不会被其他程序使用
- 程序不收集、不上传任何数据；仅向上述公开数据源与目标站点发起请求

## 致谢

- [SteamHostSync](https://github.com/Clov614/SteamHostSync) 提供 Steam hosts 候选
- [GitHub520](https://github.com/521xueweihan/GitHub520) 提供 GitHub hosts 候选
- 阿里云 / 腾讯云提供的公共 DoH 服务

## 免责声明

本项目仅供学习与个人网络优化使用。hosts 数据来自第三方公开仓库，节点可用性随网络环境与时间变化。请遵守所在地区的法律法规。

## License

[MIT](LICENSE) © 2026 xinbaji
