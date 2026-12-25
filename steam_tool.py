# -*- coding: utf-8 -*-
"""SteamHostPicker：hosts 自动获取 + 测速选优 + 本地反代 + 加速开关 + 本地仪表盘

用法:
  python steam_tool.py              # 更新 hosts 后常驻运行（会请求管理员权限）
  python steam_tool.py --once       # 只更新 hosts 并设置开机自启，不常驻
  python steam_tool.py --dry-run    # 只测速并打印优选结果，不修改任何系统设置
  python steam_tool.py --status     # 查看当前状态
  python steam_tool.py --open       # 打开仪表盘页面
  python steam_tool.py --no-hosts   # 本次跳过 hosts 更新
  python steam_tool.py --no-proxy   # 本次不启动反代
  python steam_tool.py --no-elevate # 不自动请求管理员权限
  python steam_tool.py --daemon     # 守护模式（计划任务使用）

配置文件: 同目录 config.json（配置与最近一次调优记录合一）
"""
import argparse
import asyncio
import base64
import ctypes
import datetime
import hashlib
import json
import os
import re
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

try:
    import winreg
except ImportError:
    winreg = None

FROZEN = getattr(sys, "frozen", False)
if FROZEN:
    BASE = Path(sys.executable).resolve().parent
    _MEI = Path(getattr(sys, "_MEIPASS", str(BASE)))
    # 内置资源释放到 exe 同目录；内容相同直接复用，不同（升级）则覆盖
    try:
        pairs = [(_MEI / "dashboard.html", BASE / "dashboard.html")]
        src_ssl = _MEI / "bin" / "openssl"
        if src_ssl.is_dir():
            pairs += [(f, BASE / "bin" / "openssl" / f.name) for f in src_ssl.iterdir() if f.is_file()]
        for src, dst in pairs:
            if not src.exists():
                continue
            if dst.exists() and dst.stat().st_size == src.stat().st_size and dst.read_bytes() == src.read_bytes():
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        RES = BASE if ((BASE / "dashboard.html").exists()
                       and (BASE / "bin" / "openssl" / "openssl.exe").exists()) else _MEI
    except Exception:
        RES = _MEI
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
else:
    BASE = Path(__file__).resolve().parent
    RES = BASE
CONFIG_PATH = BASE / "config.json"
TASK_NAME = "SteamCommunityTool"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CFG = {}
HOSTS_LOCK = threading.RLock()

HOSTS_BEGIN = "# >>> SteamTool BEGIN (managed by steam_tool.py) >>>"
HOSTS_END = "# <<< SteamTool END <<<"

LOG_PATH = BASE / "logs" / "steamhostpicker.log"
DASH_HTML_PATH = RES / "dashboard.html"
if not DASH_HTML_PATH.exists():
    DASH_HTML_PATH = BASE / "dashboard.html"

STEAM_DOMAINS = [
    "api.steampowered.com",
    "help.steampowered.com",
    "login.steampowered.com",
    "checkout.steampowered.com",
    "store.akamai.steamstatic.com",
    "cdn.akamai.steamstatic.com",
    "community.akamai.steamstatic.com",
    "steamcdn-a.akamaihd.net",
    "steamcommunity-a.akamaihd.net",
    "steamuserimages-a.akamaihd.net",
    "steamstore-a.akamaihd.net",
    "steamgames.com",
    "steam-chat.com",
    "media.steampowered.com",
    "community.cloudflare.steamstatic.com",
    "community.fastly.steamstatic.com",
]

GITHUB_DOMAINS = [
    "alive.github.com",
    "api.github.com",
    "api.individual.githubcopilot.com",
    "avatars.githubusercontent.com",
    "avatars0.githubusercontent.com",
    "avatars1.githubusercontent.com",
    "avatars2.githubusercontent.com",
    "avatars3.githubusercontent.com",
    "avatars4.githubusercontent.com",
    "avatars5.githubusercontent.com",
    "camo.githubusercontent.com",
    "central.github.com",
    "cloud.githubusercontent.com",
    "codeload.github.com",
    "collector.github.com",
    "desktop.githubusercontent.com",
    "favicons.githubusercontent.com",
    "gist.github.com",
    "github-cloud.s3.amazonaws.com",
    "github-com.s3.amazonaws.com",
    "github-production-release-asset-2e65be.s3.amazonaws.com",
    "github-production-repository-file-5c1aeb.s3.amazonaws.com",
    "github-production-user-asset-6210df.s3.amazonaws.com",
    "github.blog",
    "github.com",
    "github.community",
    "github.dev",
    "github.githubassets.com",
    "github.global.ssl.fastly.net",
    "github.io",
    "github.map.fastly.net",
    "githubstatus.com",
    "live.github.com",
    "media.githubusercontent.com",
    "objects.githubusercontent.com",
    "pipelines.actions.githubusercontent.com",
    "private-user-images.githubusercontent.com",
    "user-images.githubusercontent.com",
    "vscode.dev",
    "education.github.com",
]

DOCKER_DOMAINS = [
    "docker.com",
    "hub.docker.com",
    "docs.docker.com",
    "login.docker.com",
    "registry.hub.docker.com",
    "docker.io",
    "registry-1.docker.io",
    "index.docker.io",
]

GOG_DOMAINS = [
    "auth.gog.com",
    "www.gogalaxy.com",
    "remote-config.gog.com",
    "insights-collector.gog.com",
    "gameplay.gog.com",
    "gamesdb.gog.com",
    "external-accounts.gog.com",
    "www.gog.com",
]

UBISOFT_DOMAINS = [
    "static2.cdn.ubi.com",
    "static3.cdn.ubi.com",
]

_SHS_RAW = "https://raw.githubusercontent.com/Clov614/SteamHostSync/main/"
_GH520_RAW = "https://raw.githubusercontent.com/521xueweihan/GitHub520/main/hosts"


def _shs_urls(name):
    return [_SHS_RAW + name, "https://fastly.jsdelivr.net/gh/Clov614/SteamHostSync@main/" + name]


DEFAULT_CONFIG = {
    "autostart": True,
    "auto_retune": True,
    "open_dashboard": True,
    "proxy": {
        "enabled": True,
        "listen_host": "127.0.0.1",
        "listen_port": 443,
        "community_hosts": ["steamcommunity.com", "www.steamcommunity.com", "raw.githubusercontent.com", "store.steampowered.com"],
        "extra_hosts": {
            "raw.githubusercontent.com": [
                "185.199.111.133", "185.199.110.133", "185.199.108.133", "185.199.109.133",
            ],
            "store.steampowered.com": [
                "23.77.15.30", "184.28.184.117", "23.15.142.182", "23.2.86.121",
                "23.222.206.106", "23.197.226.96", "184.29.46.118", "23.201.103.62",
            ],
        },
        "upstream_ips": [
            "23.33.126.183", "23.46.155.170", "23.46.155.168",
            "23.46.155.165", "23.33.126.149", "23.46.155.164",
        ],
    },
    "hosts": {
        "sources": {"doh": True, "system_dns": True, "github_hosts": True},
        "timeout": 1.2,
        "concurrency": 64,
        "refresh_hours": 6,
        "backup_dir": "hosts_backup",
        "hosts_file": "",
    },
    "acceleration": {
        "steam": {
            "enabled": True,
            "domains": STEAM_DOMAINS,
            "urls": _shs_urls("Hosts_steam"),
        },
        "github": {
            "enabled": True,
            "domains": GITHUB_DOMAINS,
            "urls": [
                _GH520_RAW,
                "https://fastly.jsdelivr.net/gh/521xueweihan/GitHub520@main/hosts",
            ],
        },
        "docker": {
            "enabled": False,
            "domains": DOCKER_DOMAINS,
            "urls": _shs_urls("Hosts_docker"),
            "seed_ips": {
                "hub.docker.com": ["104.18.41.121", "172.64.146.135"],
                "login.docker.com": ["104.18.41.121", "172.64.146.135"],
                "docs.docker.com": ["18.65.14.8", "3.170.185.69", "108.156.245.35"],
            },
        },
        "gog": {
            "enabled": False,
            "domains": GOG_DOMAINS,
            "urls": _shs_urls("Hosts_gog"),
        },
        "ubisoft": {
            "enabled": False,
            "domains": UBISOFT_DOMAINS,
            "urls": _shs_urls("Hosts_ubisoft"),
        },
    },
    "dashboard": {
        "enabled": True,
        "host": "127.0.0.1",
        "port": 8765,
        "alias": "",
    },
    "log_file": "logs/steamhostpicker.log",
    "state": {"updated_at": "", "chosen": {}, "entries": []},
}


# ---------------------------------------------------------------------------
# 日志
# ---------------------------------------------------------------------------

LOG_MAX_BYTES = 2 * 1024 * 1024


def _rotate_log():
    try:
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > LOG_MAX_BYTES:
            old = LOG_PATH.with_name(LOG_PATH.name + ".old")
            try:
                if old.exists():
                    old.unlink()
            except Exception:
                pass
            LOG_PATH.replace(old)
    except Exception:
        pass


def log(msg):
    line = "[%s] %s" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        print(line, flush=True)
    except Exception:
        pass
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        _rotate_log()
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------

def _merge(base, override):
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def save_config(cfg):
    try:
        CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except Exception:
        return False


def load_config():
    existed = CONFIG_PATH.exists()
    raw = {}
    if existed:
        try:
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            raw = {}
    cfg = _merge(DEFAULT_CONFIG, raw if isinstance(raw, dict) else {})
    if not existed:
        save_config(cfg)
        log("已生成 config.json")
    return cfg


# ---------------------------------------------------------------------------
# 管理员权限
# ---------------------------------------------------------------------------

def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def elevate():
    """以管理员身份重启自身；用 pythonw 启动，避免弹控制台黑框。"""
    try:
        if FROZEN:
            params = subprocess.list2cmdline(sys.argv[1:])
            rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, str(BASE), 1)
            return rc > 32
        exe = sys.executable
        if exe.lower().endswith("python.exe"):
            w = Path(exe).with_name("pythonw.exe")
            if w.exists():
                exe = str(w)
        argv = [str(Path(__file__).resolve())] + sys.argv[1:]
        params = subprocess.list2cmdline(argv)
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, str(BASE), 1)
        return rc > 32
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 端口占用处理 / 启动打开仪表盘
# ---------------------------------------------------------------------------

def _port_listening(port):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.6)
            return s.connect_ex(("127.0.0.1", int(port))) == 0
    except Exception:
        return False


def _port_pids(port):
    pids = set()
    if os.name != "nt":
        return pids
    try:
        r = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True,
                           timeout=10, creationflags=NO_WINDOW)
        suffix = ":" + str(int(port))
        for line in (r.stdout or "").splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[0].upper() == "TCP" \
                    and parts[3].upper() == "LISTENING" and parts[1].endswith(suffix):
                try:
                    pids.add(int(parts[4]))
                except ValueError:
                    pass
    except Exception:
        pass
    return pids


def _proc_image(pid):
    try:
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.c_ulong(len(buf))
            if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return buf.value
            return ""
        finally:
            k32.CloseHandle(h)
    except Exception:
        return ""


def _is_our_process(pid):
    if int(pid) == os.getpid():
        return False
    img = _proc_image(pid)
    if not img:
        return False
    name = os.path.basename(img).lower()
    if name == "steamhostpicker.exe":
        return True
    if FROZEN and os.path.normcase(img) == os.path.normcase(sys.executable):
        return True
    if name in ("python.exe", "pythonw.exe"):
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "(Get-CimInstance Win32_Process -Filter 'ProcessId=%d').CommandLine" % int(pid)],
                capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW)
            return "steam_tool.py" in (r.stdout or "").lower()
        except Exception:
            return False
    return False


def _kill_pid(pid):
    try:
        subprocess.run(["taskkill", "/PID", str(int(pid)), "/F"], capture_output=True,
                       timeout=10, creationflags=NO_WINDOW)
    except Exception:
        pass


def _wait_port_free(port, timeout=4.0):
    end = time.time() + timeout
    while time.time() < end:
        if not _port_listening(port):
            return True
        time.sleep(0.2)
    return not _port_listening(port)


def _free_project_ports(ports):
    """端口被本项目旧实例占用则结束旧进程并等端口释放；返回被其他程序占用的端口列表。"""
    busy_other = []
    for port in ports:
        if not _port_listening(port):
            continue
        pids = _port_pids(port)
        ours = [p for p in pids if _is_our_process(p)]
        for p in ours:
            log("端口 %d 被本项目旧进程占用（PID %d），结束旧进程" % (port, p))
            _kill_pid(p)
        if ours and _wait_port_free(port, 4.0):
            continue
        if _port_listening(port):
            busy_other.append(port)
    return busy_other


def _open_browser_url(cfg):
    d = cfg.get("dashboard") or {}
    host = _alias(cfg) or "127.0.0.1"
    port = int(d.get("port") or 8765)
    url = "http://%s:%d/" % (host, port)
    try:
        import webbrowser
        webbrowser.open(url)
        log("已打开仪表盘: %s" % url)
    except Exception as e:
        log("打开仪表盘失败: %s" % e)


# ---------------------------------------------------------------------------
# IP / 解析 / 测速
# ---------------------------------------------------------------------------

def valid_public_ip(ip):
    try:
        parts = [int(x) for x in ip.split(".")]
        if len(parts) != 4 or any(not (0 <= p <= 255) for p in parts):
            return False
        a, b = parts[0], parts[1]
        if a in (0, 10, 127) or a >= 224:
            return False
        if a == 169 and b == 254:
            return False
        if a == 172 and 16 <= b <= 31:
            return False
        if a == 192 and b == 168:
            return False
        if a == 100 and 64 <= b <= 127:
            return False
        if a == 198 and b in (18, 19):
            return False
        if a == 198 and b == 51 and parts[2] == 100:
            return False
        if a == 192 and b == 0 and parts[2] == 2:
            return False
        if a == 203 and b == 0 and parts[2] == 113:
            return False
        return True
    except Exception:
        return False


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def doh_query(name, timeout=5):
    ips = set()
    for url in (
        "https://dns.alidns.com/resolve?name=%s&type=A" % name,
        "https://doh.pub/dns-query?name=%s&type=A" % name,
    ):
        try:
            req = urllib.request.Request(url, headers={"accept": "application/dns-json", "User-Agent": "Mozilla/5.0"})
            with _OPENER.open(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8", "ignore"))
            for ans in data.get("Answer") or []:
                if ans.get("type") == 1:
                    ip = str(ans.get("data", ""))
                    if valid_public_ip(ip):
                        ips.add(ip)
        except Exception:
            pass
    return ips


def _dns_skip_name(data, off):
    while True:
        if off >= len(data):
            return off
        ln = data[off]
        if ln == 0:
            return off + 1
        if ln & 0xC0 == 0xC0:
            return off + 2
        off += 1 + ln


def _dns_a(name, server, timeout=2.5):
    tid = int(time.time() * 1000) & 0xFFFF
    q = b""
    for part in name.strip(".").split("."):
        q += bytes([len(part)]) + part.encode("ascii")
    q += b"\x00" + struct.pack("!HH", 1, 1)
    pkt = struct.pack("!HHHHHH", tid, 0x0100, 1, 0, 0, 0) + q
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    try:
        sock.sendto(pkt, (server, 53))
        data, _ = sock.recvfrom(2048)
    finally:
        sock.close()
    if len(data) < 12:
        return set()
    _id, _flags, qd, an, _ns, _ar = struct.unpack("!HHHHHH", data[:12])
    off = 12
    for _ in range(qd):
        off = _dns_skip_name(data, off) + 4
    ips = set()
    for _ in range(an):
        off = _dns_skip_name(data, off)
        if off + 10 > len(data):
            break
        rtype, _rclass, _ttl, rdlen = struct.unpack("!HHIH", data[off:off + 10])
        off += 10
        if rtype == 1 and rdlen == 4 and off + 4 <= len(data):
            ip = ".".join(str(b) for b in data[off:off + 4])
            if valid_public_ip(ip):
                ips.add(ip)
        off += rdlen
    return ips


def system_dns(name, timeout=1.8):
    """直接向公共 DNS 服务器发 UDP 查询（含 8.8.8.8 / 114），绕过本机 hosts 与缓存。"""
    ips = set()
    for srv in ("223.5.5.5", "119.29.29.29", "114.114.114.114", "8.8.8.8"):
        try:
            ips |= _dns_a(name, srv, timeout)
        except Exception:
            pass
    return ips


CACHE_DIR = BASE / "cache"


def _cache_path(url):
    return CACHE_DIR / (hashlib.sha1(url.encode("utf-8")).hexdigest() + ".txt")


def fetch_hosts_source(url, timeout=10, cache_ttl=6 * 3600, log_fail=True):
    """拉取一个 hosts 源文本；带本地缓存，5xx 自动重试一次，失败时回退旧缓存。"""
    cp = _cache_path(url)
    if cp.exists():
        try:
            if time.time() - cp.stat().st_mtime < cache_ttl:
                return cp.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            pass
    last_err = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "steam-tool", "Accept": "application/vnd.github+json"})
            with _OPENER.open(req, timeout=timeout) as r:
                raw = r.read()
            if url.startswith("https://api.github.com/") and "/contents/" in url:
                j = json.loads(raw.decode("utf-8", "ignore"))
                text = base64.b64decode(j.get("content", "")).decode("utf-8", "ignore")
            else:
                text = raw.decode("utf-8", "ignore")
            if text.strip():
                try:
                    CACHE_DIR.mkdir(parents=True, exist_ok=True)
                    cp.write_text(text, encoding="utf-8")
                except Exception:
                    pass
                return text
            last_err = "empty response"
        except Exception as e:
            last_err = e
            if attempt == 0:
                time.sleep(0.4)
                continue
            break
    if log_fail and last_err is not None:
        log("拉取 hosts 源失败 %s: %s" % (url, last_err))
    if cp.exists():
        try:
            log("使用缓存 hosts 源: %s" % url)
            return cp.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            pass
    return None


def github_hosts(urls, timeout=10, cache_ttl=6 * 3600):
    """直连与镜像并发拉取，谁先返回可用文本就用谁；全部失败才记一条日志。"""
    urls = list(urls or [])
    if not urls:
        return {}

    def _fetch(u):
        return fetch_hosts_source(u, timeout, cache_ttl, log_fail=False)

    ex = ThreadPoolExecutor(max_workers=min(4, len(urls)))
    try:
        futs = [ex.submit(_fetch, u) for u in urls]
        for fut in as_completed(futs):
            try:
                text = fut.result()
            except Exception:
                continue
            if not text:
                continue
            result = {}
            for line in text.splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split()
                if len(parts) >= 2 and valid_public_ip(parts[0]):
                    result.setdefault(parts[1].lower(), set()).add(parts[0])
            if result:
                return result
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    log("拉取 hosts 源失败（所有镜像不可用）: %s" % ", ".join(u.rsplit("/", 1)[-1] for u in urls[:2]))
    return {}


def tcp_probe(ip, port=443, timeout=1.2, tries=3):
    """3 次 TCP 连接，至少成功 2 次才计入，返回 (成功次数, 中位延迟 ms)。被拒绝/不可达时快速失败。"""
    vals = []
    for _ in range(tries):
        t0 = time.perf_counter()
        try:
            with socket.create_connection((ip, port), timeout=timeout):
                pass
        except socket.timeout:
            continue
        except OSError:
            return None
        except Exception:
            continue
        vals.append((time.perf_counter() - t0) * 1000.0)
    if len(vals) < 2:
        return None
    vals.sort()
    return len(vals), vals[len(vals) // 2]


_VERIFY_CTX = None


def _verify_ctx():
    """全局复用 TLS 校验/探测 context，避免每次握手都重建并加载证书库。"""
    global _VERIFY_CTX
    if _VERIFY_CTX is None:
        _VERIFY_CTX = ssl.create_default_context()
    return _VERIFY_CTX


def https_ok(ip, domain, timeout=3.0, tries=1):
    """TLS 握手后发 HEAD 请求，收到 HTTP 响应才算可用。"""
    ctx = _verify_ctx()
    for _ in range(tries):
        try:
            with socket.create_connection((ip, 443), timeout=timeout) as sock:
                with ctx.wrap_socket(sock, server_hostname=domain) as ss:
                    req = ("HEAD / HTTP/1.1\r\nHost: %s\r\nUser-Agent: SteamHostPicker\r\nConnection: close\r\n\r\n" % domain)
                    ss.sendall(req.encode("ascii"))
                    data = ss.recv(64)
                    if not data.startswith(b"HTTP/"):
                        return False
        except Exception:
            return False
    return True


# ---------------------------------------------------------------------------
# hosts 管理
# ---------------------------------------------------------------------------

def hosts_path(cfg):
    p = ((cfg.get("hosts") or {}).get("hosts_file") or "").strip()
    if p:
        return Path(p)
    if os.name == "nt":
        return Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "drivers" / "etc" / "hosts"
    return Path("/etc/hosts")


def read_hosts_text(path):
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except FileNotFoundError:
        return ""


def clean_hosts_text(text, managed_domains, drop_github520=True):
    lines = text.replace("\r\n", "\n").split("\n")
    out = []
    in_block = False
    in_old_steam = False
    in_github520 = False
    for ln in lines:
        s = ln.strip()
        if s.startswith(HOSTS_BEGIN):
            in_block = True
            continue
        if s.startswith(HOSTS_END):
            in_block = False
            continue
        if in_block:
            continue
        if drop_github520 and s.startswith("# GitHub520 Host Start"):
            in_github520 = True
            continue
        if in_github520:
            if s.startswith("# GitHub520 Host End"):
                in_github520 = False
            continue
        if s.startswith("#") and "Steam Hosts" in s and ("自动生成" in s or "生成时间" in s):
            in_old_steam = True
            continue
        if in_old_steam:
            if s.startswith("#") and "Steam Hosts" in s and "结束" in s:
                in_old_steam = False
            continue
        if s == "# Steam Community local proxy":
            continue
        if s and not s.startswith("#"):
            parts = s.split()
            if len(parts) >= 2 and parts[1].lower() in managed_domains:
                continue
        out.append(ln)
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out)


def parse_old_block(text):
    """解析现有 hosts 标记块里的 域名->IP，用于测速失败时兜底。"""
    old = {}
    if HOSTS_BEGIN not in text:
        return old
    blk = text[text.find(HOSTS_BEGIN):]
    end = blk.find(HOSTS_END)
    if end > 0:
        blk = blk[:end]
    for ln in blk.splitlines():
        parts = ln.split()
        if len(parts) >= 2 and valid_public_ip(parts[0]):
            old[parts[1].lower()] = parts[0]
    return old


def build_final_hosts(cleaned, entries):
    block = [HOSTS_BEGIN] + ["%s %s" % (ip, dom) for ip, dom in entries] + [HOSTS_END]
    body = cleaned.strip("\n")
    text = (body + "\n\n" if body else "") + "\n".join(block) + "\n"
    return text


def write_hosts_file(path, text, backup_dir=None, backup=True):
    if backup and backup_dir and path.exists():
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        dst = backup_dir / ("hosts-%s.bak" % stamp)
        n = 1
        while dst.exists():
            dst = backup_dir / ("hosts-%s-%d.bak" % (stamp, n))
            n += 1
        try:
            shutil.copy2(path, dst)
            baks = sorted(backup_dir.glob("hosts-*.bak"), key=lambda p: p.stat().st_mtime)
            for old in baks[:-20]:
                try:
                    old.unlink()
                except Exception:
                    pass
        except Exception:
            pass
    path.write_text(text.replace("\n", "\r\n"), encoding="utf-8", newline="")


def flush_dns():
    """直接调 dnsapi 刷新 DNS 缓存，不起子进程、不弹窗。"""
    if os.name != "nt":
        return
    try:
        ctypes.windll.dnsapi.DnsFlushResolverCache()
    except Exception:
        pass


def read_state():
    st = CFG.get("state")
    if isinstance(st, dict):
        return st
    try:
        if CONFIG_PATH.exists():
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("state"), dict):
                return raw["state"]
    except Exception:
        pass
    return {}


def _enabled_groups(cfg):
    """返回已启用的加速分组：[(name, domains, urls), ...]"""
    acc = cfg.get("acceleration") or {}
    out = []
    if not isinstance(acc, dict):
        return out
    for name, g in acc.items():
        if not isinstance(g, dict):
            continue
        if not g.get("enabled", True):
            continue
        doms = [str(d).lower() for d in (g.get("domains") or []) if d]
        if not doms:
            continue
        out.append((name, doms, list(g.get("urls") or [])))
    return out


def _all_group_domains(cfg):
    acc = cfg.get("acceleration") or {}
    out = set()
    if isinstance(acc, dict):
        for g in acc.values():
            if isinstance(g, dict):
                out |= set(str(d).lower() for d in (g.get("domains") or []) if d)
    return out


def _alias(cfg):
    a = str(((cfg.get("dashboard") or {}).get("alias") or "")).strip().lower()
    if not a or a in ("127.0.0.1", "localhost"):
        return ""
    return a


def _group_hosts(cfg):
    gh = (cfg.get("proxy") or {}).get("group_hosts") or {}
    out = {}
    if isinstance(gh, dict):
        for g, ds in gh.items():
            out[str(g).lower()] = [str(d).lower() for d in (ds or []) if d]
    return out


def _proxy_domains(cfg, only_enabled=True):
    """走本地反代的域名：固定反代列表 + 已开启分组对应的 group_hosts。"""
    pcfg = cfg.get("proxy") or {}
    domains = [d.lower() for d in (pcfg.get("community_hosts") or [])]
    enabled = set(n for n, _l, _u in _enabled_groups(cfg))
    for g, ds in _group_hosts(cfg).items():
        if only_enabled and g not in enabled:
            continue
        for d in ds:
            if d not in domains:
                domains.append(d)
    return domains


def _all_proxy_domains(cfg):
    return _proxy_domains(cfg, only_enabled=False)


def _managed_domains(cfg):
    m = set(_all_group_domains(cfg))
    m |= set(_all_proxy_domains(cfg))
    al = _alias(cfg)
    if al:
        m.add(al)
    return m


def _prune_chosen(cfg, chosen):
    keep = set()
    for _n, lst, _u in _enabled_groups(cfg):
        keep.update(lst)
    keep -= set(_all_proxy_domains(cfg))
    return {d: v for d, v in (chosen or {}).items()
            if d in keep and isinstance(v, dict) and v.get("ip")}


def build_entries(cfg, chosen):
    """根据配置 + chosen 生成 hosts 条目（反代指向 127.0.0.1、仪表盘别名、各启用分组优选 IP）。"""
    pcfg = cfg.get("proxy") or {}
    community = _proxy_domains(cfg)
    entries = []
    seen = set()
    if pcfg.get("enabled", True):
        for d in community:
            entries.append(("127.0.0.1", d))
            seen.add(d)
    al = _alias(cfg)
    if al and al not in seen:
        entries.append(("127.0.0.1", al))
        seen.add(al)
    community_set = set(_all_proxy_domains(cfg))
    for _n, lst, _u in _enabled_groups(cfg):
        for d in lst:
            if d in seen or d in community_set:
                continue
            c = chosen.get(d)
            if isinstance(c, dict) and c.get("ip"):
                entries.append((c["ip"], d))
                seen.add(d)
    return entries


def apply_hosts(cfg, chosen, dry_run=False):
    """根据配置与 chosen 重建 hosts 标记块，写盘并同步 state；内容未变化则不写盘。"""
    if dry_run:
        return build_entries(cfg, _prune_chosen(cfg, chosen))
    with HOSTS_LOCK:
        # 重新读取最新配置，避免长耗时测速期间的设置变更被旧配置覆盖
        latest = load_config()
        chosen = _prune_chosen(latest, chosen)
        entries = build_entries(latest, chosen)
        hcfg = latest.get("hosts") or {}
        path = hosts_path(latest)
        backup_dir = BASE / (hcfg.get("backup_dir") or "hosts_backup")
        text = read_hosts_text(path)
        cleaned = clean_hosts_text(text, _managed_domains(latest), drop_github520=True)
        new_text = build_final_hosts(cleaned, entries)
        if new_text != text:
            write_hosts_file(path, new_text, backup_dir, backup=True)
            flush_dns()
        state = {
            "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "chosen": chosen,
            "entries": [{"ip": ip, "domain": d} for ip, d in entries],
        }
        latest["state"] = state
        save_config(latest)
        CFG.clear()
        CFG.update(latest)
    return entries


def _collect_candidates(cfg, groups):
    """并发收集候选：系统 DNS + DoH + 各分组 hosts 源（三者同时进行）。"""
    hcfg = cfg.get("hosts") or {}
    sources = hcfg.get("sources") or {}
    concurrency = max(4, min(int(hcfg.get("concurrency") or 32), 64))
    use_sys = bool(sources.get("system_dns", True))
    use_doh = bool(sources.get("doh", True))
    domains = []
    for _n, lst, _u in groups:
        for d in lst:
            if d not in domains:
                domains.append(d)
    candidates = {d: set() for d in domains}
    # 每组可配置 seed_ips（已知可用的固定候选，防 DNS 污染导致候选全错）
    acc = cfg.get("acceleration") or {}
    for name, lst, _u in groups:
        seeds = ((acc.get(name) or {}).get("seed_ips") or {})
        if isinstance(seeds, dict):
            for d, ips in seeds.items():
                d = str(d).lower()
                if d in candidates:
                    for ip in (ips or []):
                        if valid_public_ip(ip):
                            candidates[d].add(ip)

    def dns_work(d):
        ips = set()
        if use_sys:
            try:
                ips |= system_dns(d)
            except Exception:
                pass
        if use_doh:
            try:
                ips |= doh_query(d)
            except Exception:
                pass
        return ips

    url_domains = {}
    if sources.get("github_hosts", True):
        for _n, lst, urls in groups:
            for u in urls or []:
                url_domains.setdefault(u, set()).update(lst)

    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        dns_futs = {ex.submit(dns_work, d): d for d in domains} if (use_sys or use_doh) else {}
        src_futs = {ex.submit(github_hosts, [u]): doms for u, doms in url_domains.items()}
        for fut in as_completed(dns_futs):
            d = dns_futs[fut]
            try:
                candidates[d] |= fut.result()
            except Exception:
                pass
        for fut in as_completed(src_futs):
            doms = src_futs[fut]
            try:
                gh = fut.result()
            except Exception:
                gh = {}
            for d in doms:
                if d in candidates:
                    candidates[d] |= gh.get(d, set())
    return candidates


def _pick_best(cfg, domains, candidates, timeout=None):
    """TCP 按 IP 去重测速 -> 每域名按成功次数/延迟排序 -> 全部候选并发做 HTTPS 实测（必须收到 HTTP 响应）。"""
    hcfg = cfg.get("hosts") or {}
    base_timeout = float(hcfg.get("timeout") or 1.2)
    timeout = base_timeout if timeout is None else timeout
    concurrency = max(1, min(int(hcfg.get("concurrency") or 64), 64))
    chosen = {}
    ips = set()
    for d in domains:
        ips |= candidates.get(d, set())
    ip_lat = {}
    if ips:
        with ThreadPoolExecutor(max_workers=min(concurrency, len(ips))) as ex:
            futs = {ex.submit(tcp_probe, ip, 443, timeout): ip for ip in ips}
            for fut in as_completed(futs):
                ip = futs[fut]
                try:
                    p = fut.result()
                except Exception:
                    p = None
                if p is not None:
                    ip_lat[ip] = p
    ranked = {}
    tasks = []
    for d in domains:
        arr = []
        for ip in candidates.get(d, set()):
            p = ip_lat.get(ip)
            if p is not None:
                arr.append((p[0], p[1], ip))
        arr.sort(key=lambda x: (-x[0], x[1]))
        ranked[d] = arr[:32]
        for rank, (_cnt, med, ip) in enumerate(ranked[d]):
            tasks.append((d, rank, med, ip))

    best = {}
    if tasks:
        with ThreadPoolExecutor(max_workers=min(concurrency, len(tasks))) as ex:
            futs = {ex.submit(https_ok, ip, d, 3.5): (d, rank, med, ip) for d, rank, med, ip in tasks}
            for fut in as_completed(futs):
                d, rank, med, ip = futs[fut]
                try:
                    ok = fut.result()
                except Exception:
                    ok = False
                if ok:
                    cur = best.get(d)
                    if cur is None or rank < cur[0]:
                        best[d] = (rank, ip, med)
    for d in domains:
        b = best.get(d)
        if b:
            chosen[d] = (b[1], b[2])
    return chosen


def _history_ips(cfg, domains):
    """收集历史 IP：当前 state、hosts 标记块、最近 hosts 备份（域名 -> [ip, ...]）。"""
    wanted = set(d.lower() for d in domains)
    hist = {}

    def add(d, ip):
        d = str(d).lower()
        if d in wanted and valid_public_ip(ip) and ip not in hist.get(d, []):
            hist.setdefault(d, []).append(ip)

    st = (cfg.get("state") or {}).get("chosen") or {}
    for d, v in st.items():
        if isinstance(v, dict) and v.get("ip"):
            add(d, v["ip"])
    for d, ip in parse_old_block(read_hosts_text(hosts_path(cfg))).items():
        add(d, ip)
    missing = wanted - set(hist.keys())
    if missing:
        bdir = BASE / ((cfg.get("hosts") or {}).get("backup_dir") or "hosts_backup")
        try:
            baks = sorted(bdir.glob("hosts-*.bak"), key=lambda p: p.stat().st_mtime, reverse=True)[:15]
        except Exception:
            baks = []
        for bak in baks:
            if not missing:
                break
            try:
                txt = bak.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            for d, ip in parse_old_block(txt).items():
                add(d, ip)
            missing = wanted - set(hist.keys())
    return hist


def _select_groups(cfg, groups):
    if not groups:
        return {}
    domains = []
    for _n, lst, _u in groups:
        for d in lst:
            if d not in domains:
                domains.append(d)
    hist = _history_ips(cfg, domains)
    candidates = _collect_candidates(cfg, groups)
    for d, ips in hist.items():
        if d in candidates:
            candidates[d].update(ips)

    chosen = _pick_best(cfg, domains, candidates)

    # 仍有域名没选出：补查一轮 DNS/DoH 后对全部候选再测一次
    missing = [d for d in domains if d not in chosen]
    if missing:
        log("补测域名: %s" % ", ".join(missing))
        for d in missing:
            try:
                candidates[d] |= system_dns(d)
            except Exception:
                pass
            try:
                candidates[d] |= doh_query(d)
            except Exception:
                pass
        chosen.update(_pick_best(cfg, missing, candidates))
        missing = [d for d in domains if d not in chosen]

    # 仍无通过 HTTP 实测的节点：沿用历史 IP（不删已有条目）
    for d in missing:
        h = hist.get(d) or []
        if h:
            chosen[d] = (h[0], 0)
            log("沿用历史 IP: %s -> %s" % (d, h[0]))
        else:
            log("跳过: %s 无可用 IP" % d)
    return chosen



def update_hosts(cfg, dry_run=False, only_groups=None):
    """自动获取候选 IP -> 测速 -> 选优 -> 重建 hosts 标记块。返回 (chosen_new, entries)。

    only_groups: 仅测速这些分组（增量），其它已启用分组的已有结果保留。
    """
    groups = _enabled_groups(cfg)
    proxied = set(_all_proxy_domains(cfg))
    if proxied:
        # 已走本地反代的域名不再参与 hosts 测速
        groups = [(n, [d for d in lst if d not in proxied], u) for n, lst, u in groups]
        groups = [g for g in groups if g[1]]
    if only_groups:
        og = set(only_groups)
        groups = [g for g in groups if g[0] in og]
    chosen_new = _select_groups(cfg, groups)
    prev = {}
    st = cfg.get("state") or {}
    for d, v in (st.get("chosen") or {}).items():
        if isinstance(v, dict) and v.get("ip"):
            prev[d] = {"ip": v.get("ip"), "ms": v.get("ms", 0)}
    for d, (ip, ms) in chosen_new.items():
        prev[d] = {"ip": ip, "ms": round(float(ms))}
    entries = apply_hosts(cfg, prev, dry_run=dry_run)
    return chosen_new, entries



def print_result(chosen):
    try:
        print("")
        print("%-40s %-16s %s" % ("domain", "ip", "latency"))
        print("-" * 72)
        for d in sorted(chosen):
            ip, ms = chosen[d]
            print("%-40s %-16s %.0f ms" % (d, ip, ms))
        print("")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 证书
# ---------------------------------------------------------------------------

def find_openssl():
    """优先用内置 openssl（打包进 exe 的 _MEIPASS 或项目 bin/openssl），再退回系统 PATH / Git。"""
    for base in (RES, BASE):
        bundled = base / "bin" / "openssl" / "openssl.exe"
        if bundled.exists():
            return str(bundled)
    p = shutil.which("openssl")
    if p:
        return p
    for cand in (
        r"C:\Program Files\Git\usr\bin\openssl.exe",
        r"C:\Program Files\Git\mingw64\bin\openssl.exe",
        r"C:\Program Files\OpenSSL-Win64\bin\openssl.exe",
    ):
        if os.path.exists(cand):
            return cand
    return None


def cert_sans(cert_path, openssl):
    r = subprocess.run(
        [openssl, "x509", "-in", str(cert_path), "-noout", "-ext", "subjectAltName"],
        capture_output=True, text=True, creationflags=NO_WINDOW,
    )
    sans = set()
    for part in (r.stdout or "").replace("\n", ",").split(","):
        part = part.strip()
        if part.startswith("DNS:"):
            sans.add(part[4:].strip().lower())
    return sans


def ensure_certs(extra_domains=None):
    """确保证书存在且 SAN 覆盖所有反代域名；不覆盖则用现有 CA 重新签发服务器证书。"""
    certs = BASE / "certs"
    ca_crt, ca_key = certs / "ca.crt", certs / "ca.key"
    srv_crt, srv_key = certs / "server.crt", certs / "server.key"
    required = {"steamcommunity.com", "*.steamcommunity.com"}
    for d in (extra_domains or []):
        if d and not d.startswith("*"):
            required.add(d.lower())
        elif d:
            required.add(d.lower())

    openssl = find_openssl()
    conf = None
    for base in (RES, BASE):
        cand = base / "bin" / "openssl" / "openssl.cnf"
        if cand.exists():
            conf = cand
            break
    env = dict(os.environ)
    if conf is not None:
        env["OPENSSL_CONF"] = str(conf)

    def run(args):
        subprocess.run([openssl] + args, check=True, capture_output=True,
                       creationflags=NO_WINDOW, env=env)

    if not ca_crt.exists() or not ca_key.exists():
        if not openssl:
            log("缺少 openssl，无法自动生成证书")
            return False
        certs.mkdir(parents=True, exist_ok=True)
        run(["genrsa", "-out", str(ca_key), "2048"])
        run(["req", "-x509", "-new", "-nodes", "-key", str(ca_key), "-sha256", "-days", "3650",
             "-subj", "/CN=SteamCommunity Local Proxy CA",
             "-addext", "basicConstraints=critical,CA:TRUE",
             "-addext", "keyUsage=critical,keyCertSign,cRLSign",
             "-out", str(ca_crt)])
        log("已生成自签 CA")

    need_issue = not (srv_crt.exists() and srv_key.exists())
    if not need_issue and openssl:
        try:
            if not required.issubset(cert_sans(srv_crt, openssl)):
                need_issue = True
        except Exception:
            need_issue = True

    if need_issue:
        if not openssl:
            log("缺少 openssl，无法签发服务器证书")
            return False
        certs.mkdir(parents=True, exist_ok=True)
        run(["genrsa", "-out", str(srv_key), "2048"])
        run(["req", "-new", "-key", str(srv_key), "-subj", "/CN=steamcommunity.com",
             "-out", str(certs / "server.csr")])
        ext = certs / "ext.cnf"
        ext.write_text(
            "basicConstraints=CA:FALSE\nkeyUsage=digitalSignature,keyEncipherment\n"
            "extendedKeyUsage=serverAuth\n"
            "subjectAltName=" + ",".join("DNS:%s" % d for d in sorted(required)) + "\n",
            encoding="utf-8",
        )
        run(["x509", "-req", "-in", str(certs / "server.csr"), "-CA", str(ca_crt),
             "-CAkey", str(ca_key), "-CAcreateserial", "-out", str(srv_crt),
             "-days", "825", "-sha256", "-extfile", str(ext)])
        log("已签发服务器证书（SAN: %s）" % ", ".join(sorted(required)))
    return True


def _cert_der(pem_path):
    txt = Path(pem_path).read_text(encoding="utf-8")
    b64 = "".join(line.strip() for line in txt.splitlines() if not line.startswith("-----"))
    return base64.b64decode(b64)


def _cert_thumbprint(pem_path):
    return hashlib.sha1(_cert_der(pem_path)).hexdigest().upper()


_CA_CACHE = {"ts": 0.0, "val": False}


def ca_trusted():
    """直接查注册表判断 CA 是否已在受信任根，结果缓存 30 秒。"""
    now = time.time()
    if now - _CA_CACHE["ts"] < 30:
        return _CA_CACHE["val"]
    ca = BASE / "certs" / "ca.crt"
    ok = False
    if ca.exists() and winreg is not None:
        tp = _cert_thumbprint(ca)
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                k = winreg.OpenKey(root, r"SOFTWARE\Microsoft\SystemCertificates\Root\Certificates" + "\\" + tp)
                winreg.CloseKey(k)
                ok = True
                break
            except OSError:
                continue
    _CA_CACHE["ts"] = now
    _CA_CACHE["val"] = ok
    return ok


def _add_cert_to_store(der, store_flag):
    """用 crypt32 API 把证书加进根存储，纯 Python 无子进程。"""
    crypt32 = ctypes.windll.crypt32
    crypt32.CertOpenStore.restype = ctypes.c_void_p
    crypt32.CertOpenStore.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]
    pv = ctypes.cast(ctypes.c_wchar_p("ROOT"), ctypes.c_void_p)
    store = crypt32.CertOpenStore(10, 0, None, store_flag | 0x4000, pv)  # CERT_STORE_PROV_SYSTEM_W + OPEN_EXISTING
    if not store:
        return False
    try:
        crypt32.CertCreateCertificateContext.restype = ctypes.c_void_p
        crypt32.CertCreateCertificateContext.argtypes = [ctypes.c_uint, ctypes.c_char_p, ctypes.c_uint]
        ctx = crypt32.CertCreateCertificateContext(0x00000001, der, len(der))  # X509_ASN_ENCODING
        if not ctx:
            return False
        try:
            crypt32.CertAddCertificateContextToStore.restype = ctypes.c_int
            crypt32.CertAddCertificateContextToStore.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]
            return bool(crypt32.CertAddCertificateContextToStore(store, ctx, 3, None))  # CERT_STORE_ADD_REPLACE_EXISTING
        finally:
            crypt32.CertFreeCertificateContext.argtypes = [ctypes.c_void_p]
            crypt32.CertFreeCertificateContext(ctx)
    finally:
        crypt32.CertCloseStore.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        crypt32.CertCloseStore(store, 0)


def install_ca():
    ca = BASE / "certs" / "ca.crt"
    if not ca.exists() or os.name != "nt":
        return False
    der = _cert_der(ca)
    _CA_CACHE["ts"] = 0.0
    try:
        if _add_cert_to_store(der, 0x20000):  # CERT_SYSTEM_STORE_LOCAL_MACHINE
            return True
    except Exception:
        pass
    try:
        return _add_cert_to_store(der, 0x10000)  # CERT_SYSTEM_STORE_CURRENT_USER
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 开机自启
# ---------------------------------------------------------------------------

def _startup_vbs():
    startup = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    return startup / "steam-community-tool.vbs"


def _remove_old_startup():
    old = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "steam-community-proxy.vbs"
    try:
        if old.exists():
            old.unlink()
    except Exception:
        pass


def setup_autostart(cfg):
    enabled = bool(cfg.get("autostart", True))
    script = Path(__file__).resolve()
    py = Path(sys.executable)
    if py.name.lower() == "python.exe":
        w = py.with_name("pythonw.exe")
        if w.exists():
            py = w

    if enabled:
        if FROZEN:
            tr = '"%s" --daemon' % sys.executable
            run_stmt = '"""%s"" --daemon"' % sys.executable
        else:
            tr = '"%s" "%s" --daemon' % (py, script)
            run_stmt = '"""%s"" ""%s"" --daemon"' % (py, script)
        try:
            r = subprocess.run(
                ["schtasks", "/Create", "/F", "/TN", TASK_NAME, "/TR", tr, "/SC", "ONLOGON", "/RL", "HIGHEST"],
                capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW,
            )
            ok = r.returncode == 0
        except Exception:
            ok = False
        if ok:
            log("开机自启已设置（计划任务 %s）" % TASK_NAME)
            _remove_old_startup()
            return True
        log("计划任务创建失败（可能缺少管理员权限），改用启动文件夹自启")
        try:
            vbs = _startup_vbs()
            vbs.parent.mkdir(parents=True, exist_ok=True)
            vbs.write_text(
                'Set WshShell = CreateObject("WScript.Shell")\r\n'
                'WshShell.CurrentDirectory = "%s"\r\n'
                'WshShell.Run %s, 0, False\r\n' % (BASE, run_stmt),
                encoding="ascii", errors="ignore",
            )
            _remove_old_startup()
            return True
        except Exception as e:
            log("写启动文件夹失败: %s" % e)
            return False
    else:
        try:
            subprocess.run(["schtasks", "/Delete", "/F", "/TN", TASK_NAME], capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
        except Exception:
            pass
        for f in (_startup_vbs(), _remove_old_startup_path()):
            try:
                if f.exists():
                    f.unlink()
            except Exception:
                pass
        log("开机自启已关闭")
        return False


def _remove_old_startup_path():
    return Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "steam-community-proxy.vbs"


# ---------------------------------------------------------------------------
# 本地反代（绕过 steamcommunity.com 的 SNI 阻断）
# ---------------------------------------------------------------------------

HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-connection", "proxy-authenticate",
    "proxy-authorization", "te", "trailer", "trailers", "upgrade",
}

UPSTREAMS = []
EXTRA_UPSTREAMS = {}
SERVER_CTX = None
UPSTREAM_CTX = None


def _server_ctx():
    certs = BASE / "certs"
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(certs / "server.crt"), str(certs / "server.key"))
    ctx.set_alpn_protocols(["http/1.1"])
    return ctx


def _upstream_ctx():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ctx.set_alpn_protocols(["http/1.1"])
    return ctx


def chunked_complete(data):
    pos = 0
    while True:
        idx = data.find(b"\r\n", pos)
        if idx < 0:
            return False
        size_line = data[pos:idx].split(b";")[0].strip()
        try:
            size = int(size_line, 16)
        except ValueError:
            return False
        pos = idx + 2
        if size == 0:
            return len(data) >= pos + 2
        if len(data) < pos + size + 2:
            return False
        pos += size + 2


async def read_head(reader):
    head = b""
    while b"\r\n\r\n" not in head:
        chunk = await reader.read(65536)
        if not chunk:
            return None
        head += chunk
        if len(head) > 2 * 1024 * 1024:
            return None
    head, _, rest = head.partition(b"\r\n\r\n")
    return head, rest


async def read_request_body(reader, rest, headers):
    te = headers.get("transfer-encoding", "").lower()
    if "chunked" in te:
        data = rest
        while not chunked_complete(data):
            c = await reader.read(65536)
            if not c:
                break
            data += c
        return data
    cl = headers.get("content-length")
    if cl:
        try:
            n = int(cl)
        except ValueError:
            return b""
        data = rest
        while len(data) < n:
            c = await reader.read(n - len(data))
            if not c:
                break
            data += c
        return data[:n]
    return b""


async def read_response(reader):
    status_line = await reader.readline()
    if not status_line:
        return None
    while status_line.startswith(b"HTTP/1.1 100") or status_line.startswith(b"HTTP/1.0 100"):
        while True:
            line = await reader.readline()
            if line in (b"\r\n", b"\n", b""):
                break
        status_line = await reader.readline()
        if not status_line:
            return None
    raw_lines = []
    headers = {}
    while True:
        line = await reader.readline()
        if not line or line in (b"\r\n", b"\n"):
            break
        raw_lines.append(line.rstrip(b"\r\n"))
        k, _, v = line.partition(b":")
        headers[k.strip().lower().decode("latin1")] = v.strip().decode("latin1")
    return status_line, headers, raw_lines


PREFERRED_UPSTREAM = {}


async def _try_upstream(ip, out_bytes, total_timeout=6.0):
    """尝试一个上游：建连、发请求、读到响应头。成功返回 (reader, writer, resp)，否则抛异常。"""
    reader = writer = None
    try:
        async def _do():
            nonlocal reader, writer
            reader, writer = await asyncio.open_connection(ip, 443, ssl=UPSTREAM_CTX, server_hostname=None)
            writer.write(out_bytes)
            await writer.drain()
            resp = await read_response(reader)
            if resp is None:
                raise RuntimeError("empty response")
            return resp

        resp = await asyncio.wait_for(_do(), timeout=total_timeout)
        return reader, writer, resp
    except BaseException:
        if writer is not None:
            try:
                writer.close()
            except Exception:
                pass
        raise


async def _acquire_upstream(req_host, out_bytes):
    """获取一个可用上游：首选上次成功节点，失败则其余节点并发竞速；全失败时刷新池子再试一轮。"""
    for attempt in range(2):
        pool = list(EXTRA_UPSTREAMS.get(req_host) or UPSTREAMS)
        if not pool:
            continue
        preferred = PREFERRED_UPSTREAM.get(req_host)
        order = ([preferred] if preferred in pool else []) + [ip for ip in pool if ip != preferred]
        got = None
        if order:
            try:
                r, w, resp = await _try_upstream(order[0], out_bytes, total_timeout=4.0)
                got = (order[0], r, w, resp)
            except Exception:
                got = None
        if got is None and len(order) > 1:
            task_map = {}
            for ip in order[1:]:
                t = asyncio.create_task(_try_upstream(ip, out_bytes, total_timeout=8.0))
                task_map[t] = ip
            try:
                pending = set(task_map)
                while pending and got is None:
                    done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED, timeout=9)
                    if not done:
                        break
                    for t in done:
                        if t.cancelled():
                            continue
                        try:
                            r, w, resp = t.result()
                        except Exception:
                            continue
                        if got is None:
                            got = (task_map[t], r, w, resp)
                        else:
                            try:
                                w.close()
                            except Exception:
                                pass
            finally:
                for t in task_map:
                    if not t.done():
                        t.cancel()
        if got is not None:
            PREFERRED_UPSTREAM[req_host] = got[0]
            return got
        # 全部失败：刷新上游池（重新探测候选），再试一轮
        if attempt == 0:
            try:
                await asyncio.to_thread(retune_proxy_domain, CFG, req_host)
            except Exception:
                pass
    return None


async def handle_client(client_reader, client_writer):
    up_writer = None
    try:
        req = await read_head(client_reader)
        if not req:
            return
        head, rest = req
        lines = head.split(b"\r\n")
        parts = lines[0].split(b" ", 2)
        if len(parts) < 3:
            return
        method, target, _version = parts

        req_headers = {}
        raw_req_lines = []
        for line in lines[1:]:
            if not line:
                continue
            k, _, v = line.partition(b":")
            req_headers[k.strip().lower().decode("latin1")] = v.strip().decode("latin1")
            raw_req_lines.append(line)

        body = await read_request_body(client_reader, rest, req_headers)

        out = bytearray()
        out += method + b" " + target + b" HTTP/1.1\r\n"
        for line in raw_req_lines:
            k = line.partition(b":")[0].strip().lower().decode("latin1")
            if k in HOP_BY_HOP:
                continue
            out += line + b"\r\n"
        out += b"Connection: close\r\n\r\n"
        out += body

        up_reader = None
        req_host = req_headers.get("host", "").split(":")[0].strip().lower()
        got = await _acquire_upstream(req_host, bytes(out))
        if got is None:
            log("反代 502: %s 上游全部失败" % req_host)
            client_writer.write(
                b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
            )
            await client_writer.drain()
            return
        up_ip, up_reader, up_writer, resp = got
        status_line, resp_headers, raw_resp_lines = resp

        out_head = bytearray()
        out_head += status_line
        for line in raw_resp_lines:
            k = line.partition(b":")[0].strip().lower().decode("latin1")
            if k in HOP_BY_HOP:
                continue
            out_head += line + b"\r\n"
        out_head += b"Connection: close\r\n\r\n"
        client_writer.write(out_head)
        await client_writer.drain()

        # 流式转发响应体：边读边写，内存占用低、首字节更快
        try:
            while True:
                chunk = await asyncio.wait_for(up_reader.read(65536), timeout=45)
                if not chunk:
                    break
                client_writer.write(chunk)
                await client_writer.drain()
        except asyncio.TimeoutError:
            log("反代 504: %s 读取响应体超时" % req_host)
        except Exception:
            pass
    except Exception:
        try:
            client_writer.write(
                b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
            )
            await client_writer.drain()
        except Exception:
            pass
    finally:
        try:
            client_writer.close()
        except Exception:
            pass
        if up_writer is not None:
            try:
                up_writer.close()
            except Exception:
                pass


async def refresh_loop(cfg, hours):
    """每 15 秒检查一次是否到期，定时刷新修改后立即生效。"""
    try:
        h = float((CFG.get("hosts") or {}).get("refresh_hours", hours))
    except Exception:
        h = hours
    last = time.time()
    while True:
        await asyncio.sleep(15)
        try:
            h = float((CFG.get("hosts") or {}).get("refresh_hours", hours))
        except Exception:
            continue
        if not h or h <= 0:
            last = time.time()
            continue
        if time.time() - last < h * 3600:
            continue
        last = time.time()
        if DASH_STATE["retune_running"] or AUTO_STATE["running"]:
            continue
        log("定时刷新 hosts ...")
        try:
            fresh = load_config()
            if not _enabled_groups(fresh):
                continue
            chosen, _entries = await asyncio.to_thread(update_hosts, fresh, False)
            log("hosts 已刷新，%d 个域名" % len(chosen))
        except Exception as e:
            log("定时刷新 hosts 失败: %s" % e)


# ---------------------------------------------------------------------------
# 仪表盘（本地 HTTP，127.0.0.1）
# ---------------------------------------------------------------------------

START_TS = time.time()
DASH_STATE = {"retune_running": False, "retune_pending": 0, "retune_started": 0.0, "retune_last": "", "retune_error": ""}
CHECK_CACHE = {"ts": 0.0, "data": None, "sig": None}
CHECK_LOCK = threading.Lock()
TASK_CACHE = {"ts": 0.0, "ok": False}

BASE_CHECK_TARGETS = [
    ("steam_community", "Steam 社区", "steamcommunity.com", "/"),
    ("steam_workshop", "Steam 创意工坊", "steamcommunity.com", "/workshop/"),
    ("steam_store", "Steam 商店", "store.steampowered.com", "/"),
    ("github", "GitHub", "github.com", "/"),
    ("raw_github", "raw.githubusercontent.com", "raw.githubusercontent.com",
     "/BeyondDimension/SteamTools/master/README.md"),
]
GROUP_CHECKS = {
    "docker": [("docker_hub", "Docker Hub", "hub.docker.com", "/")],
    "gog": [("gog", "GOG", "www.gog.com", "/")],
    "ubisoft": [("ubisoft", "Ubisoft", "static2.cdn.ubi.com", "/")],
}


def _check_targets(cfg):
    targets = list(BASE_CHECK_TARGETS)
    acc = cfg.get("acceleration") or {}
    seen = set(t[0] for t in targets)
    for g in ("docker", "gog", "ubisoft"):
        if (acc.get(g) or {}).get("enabled"):
            for t in GROUP_CHECKS[g]:
                if t[0] not in seen:
                    targets.append(t)
                    seen.add(t[0])
    return targets


_HEAD_CTX = None
_HEAD_CTX_CA = False


def _head_ctx():
    global _HEAD_CTX, _HEAD_CTX_CA
    ca = BASE / "certs" / "ca.crt"
    has_ca = ca.exists()
    if _HEAD_CTX is None or (has_ca and not _HEAD_CTX_CA):
        ctx = ssl.create_default_context()
        if has_ca:
            try:
                ctx.load_verify_locations(cafile=str(ca))
                _HEAD_CTX_CA = True
            except Exception:
                pass
        _HEAD_CTX = ctx
    return _HEAD_CTX


def _http_head(host, path, timeout=10):
    t0 = time.perf_counter()
    try:
        ctx = _head_ctx()
        with socket.create_connection((host, 443), timeout=timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as ss:
                req = ("HEAD %s HTTP/1.1\r\nHost: %s\r\nUser-Agent: SteamHostPicker-Dashboard\r\nConnection: close\r\n\r\n" % (path, host))
                ss.sendall(req.encode("ascii"))
                data = ss.recv(256)
        ms = round((time.perf_counter() - t0) * 1000)
        if data.startswith(b"HTTP/"):
            parts = data.split(b" ", 2)
            code = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
            # 收到 HTTP 响应即说明连接与 TLS 正常（CDN 根路径返回 403/404 属正常）
            return {"ok": 0 < code < 500, "code": code, "ms": ms, "error": ""}
        return {"ok": False, "code": 0, "ms": ms, "error": "no response"}
    except Exception as e:
        return {"ok": False, "code": 0, "ms": round((time.perf_counter() - t0) * 1000), "error": str(e)[:100]}


def run_checks():
    targets = _check_targets(CFG)
    sig = tuple(t[0] for t in targets)
    with CHECK_LOCK:
        now = time.time()
        if CHECK_CACHE["data"] and CHECK_CACHE["sig"] == sig and now - CHECK_CACHE["ts"] < 15.0:
            return CHECK_CACHE["data"]
        out = {}
        with ThreadPoolExecutor(max_workers=len(targets)) as ex:
            futs = {ex.submit(_http_head, host, path): (key, label, host) for key, label, host, path in targets}
            for fut in as_completed(futs):
                key, label, host = futs[fut]
                try:
                    r = fut.result()
                except Exception as e:
                    r = {"ok": False, "code": 0, "ms": 0, "error": str(e)[:100]}
                r["label"] = label
                r["host"] = host
                out[key] = r
        CHECK_CACHE["data"] = out
        CHECK_CACHE["ts"] = now
        CHECK_CACHE["sig"] = sig
        _maybe_auto_retune(out)
        return out


def _port_open(host, port, timeout=1.5):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def _task_exists():
    if time.time() - TASK_CACHE["ts"] < 60:
        return TASK_CACHE["ok"]
    try:
        r = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME], capture_output=True, text=True,
                           timeout=10, creationflags=NO_WINDOW)
        ok = r.returncode == 0
    except Exception:
        ok = False
    TASK_CACHE["ts"] = time.time()
    TASK_CACHE["ok"] = ok
    return ok


def build_status(cfg):
    pcfg = cfg.get("proxy") or {}
    dcfg = cfg.get("dashboard") or {}
    host = pcfg.get("listen_host") or "127.0.0.1"
    port = int(pcfg.get("listen_port") or 443)
    state = read_state()
    kind_of = {}
    for name, g in (cfg.get("acceleration") or {}).items():
        if isinstance(g, dict):
            for d in (g.get("domains") or []):
                kind_of[str(d).lower()] = name
    community_set = set(_all_proxy_domains(cfg))
    alias = _alias(cfg)
    chosen = state.get("chosen") or {}
    entries = []
    for e in state.get("entries") or []:
        d = (e.get("domain") or "").lower()
        if d in community_set:
            kind = "community"
        elif alias and d == alias:
            kind = "alias"
        else:
            kind = kind_of.get(d, "other")
        c = chosen.get(d) or {}
        entries.append({"domain": d, "ip": e.get("ip", ""), "kind": kind, "ms": c.get("ms")})
    text = read_hosts_text(hosts_path(cfg))
    return {
        "ok": True,
        "service": {
            "pid": os.getpid(),
            "started_at": datetime.datetime.fromtimestamp(START_TS).strftime("%Y-%m-%d %H:%M:%S"),
            "uptime_s": int(time.time() - START_TS),
            "proxy": {"host": host, "port": port, "listening": _port_open(host, port),
                      "upstreams": len(pcfg.get("upstream_ips") or [])},
            "dashboard": {"host": dcfg.get("host") or "127.0.0.1", "port": int(dcfg.get("port") or 8765)},
        },
        "autostart": {"enabled": bool(cfg.get("autostart", True)), "task_exists": _task_exists()},
        "ca_trusted": ca_trusted(),
        "hosts": {"block_present": HOSTS_BEGIN in text, "entries": len(entries)},
        "state": {"updated_at": state.get("updated_at", ""), "chosen": chosen, "entries": entries},
        "checks": run_checks(),
        "retune": {
            "running": DASH_STATE["retune_running"],
            "started_at": DASH_STATE["retune_started"],
            "last": DASH_STATE["retune_last"],
            "error": DASH_STATE["retune_error"],
        },
        "config": dict(cfg, state={}),
        "paths": {
            "backup": str((BASE / ((cfg.get("hosts") or {}).get("backup_dir") or "hosts_backup")).resolve()),
            "logs": str(LOG_PATH.parent.resolve()),
            "hosts": str(hosts_path(cfg)),
        },
    }


def tail_log(n=200):
    try:
        with open(LOG_PATH, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 96 * 1024))
            data = f.read().decode("utf-8", errors="ignore")
        return data.splitlines()[-n:]
    except Exception:
        return []


def set_autostart(enabled):
    cfg = load_config()
    cfg["autostart"] = bool(enabled)
    save_config(cfg)
    setup_autostart(cfg)
    return cfg


# ---------------------------------------------------------------------------
# 异常自动调优：连接检测失败时，只对出问题的域名重新调优
# ---------------------------------------------------------------------------

CHECK_TO_DOMAIN = {
    "steam_community": "steamcommunity.com",
    "steam_workshop": "steamcommunity.com",
    "steam_store": "store.steampowered.com",
    "github": "github.com",
    "raw_github": "raw.githubusercontent.com",
    "docker_hub": "hub.docker.com",
    "gog": "www.gog.com",
    "ubisoft": "static2.cdn.ubi.com",
}
AUTO_COOLDOWN = 45.0
AUTO_LOCK = threading.Lock()
AUTO_STATE = {"cooldown": {}, "running": False}


_NOSNI_CTX = None


def _nosni_ctx():
    global _NOSNI_CTX
    if _NOSNI_CTX is None:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        _NOSNI_CTX = ctx
    return _NOSNI_CTX


def probe_no_sni(ip, domain, timeout=4):
    """无 SNI 直连上游，发 HEAD 请求测活，返回延迟 ms 或 None。"""
    t0 = time.perf_counter()
    try:
        ctx = _nosni_ctx()
        with socket.create_connection((ip, 443), timeout=timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=None) as ss:
                req = ("HEAD / HTTP/1.1\r\nHost: %s\r\nUser-Agent: SteamHostPicker\r\nConnection: close\r\n\r\n" % domain)
                ss.sendall(req.encode("ascii"))
                data = ss.recv(64)
                if data.startswith(b"HTTP/"):
                    return round((time.perf_counter() - t0) * 1000)
    except Exception:
        pass
    return None


def retune_proxy_domain(cfg, domain):
    """反代域名异常：刷新候选（DoH / 系统 DNS + 现有池），并发探测无 SNI 上游，把可用节点排到前面。"""
    base_pool = list(EXTRA_UPSTREAMS.get(domain) or UPSTREAMS)
    cands = set(base_pool)
    for _ in range(2):
        try:
            cands |= doh_query(domain)
        except Exception:
            pass
    try:
        cands |= system_dns(domain)
    except Exception:
        pass
    cands = [ip for ip in cands if valid_public_ip(ip)]
    scored = []
    if cands:
        with ThreadPoolExecutor(max_workers=min(8, len(cands))) as ex:
            futs = {ex.submit(probe_no_sni, ip, domain): ip for ip in cands}
            for fut in as_completed(futs):
                ip = futs[fut]
                try:
                    ms = fut.result()
                except Exception:
                    ms = None
                if ms is not None:
                    scored.append((ms, ip))
    scored.sort()
    working = [ip for ms, ip in scored]
    if working:
        rest = [ip for ip in base_pool if ip not in working]
        new_pool = working + rest
        if domain in EXTRA_UPSTREAMS:
            EXTRA_UPSTREAMS[domain] = new_pool
        else:
            UPSTREAMS[:] = new_pool
    return working


def retune_hosts_domain(cfg, domain):
    """单个 hosts 域名重新测速选优，更新 hosts 标记块与 config.json。返回 (ip, ms) 或 None。"""
    groups = _enabled_groups(cfg)
    dom_groups = []
    for g in groups:
        if domain in g[1]:
            dom_groups.append((g[0], [domain], g[2]))
    if not dom_groups:
        urls = []
        for g in groups:
            for u in g[2]:
                if u not in urls:
                    urls.append(u)
        dom_groups = [("_", [domain], urls)]
    chosen_new = _select_groups(cfg, dom_groups)
    pick = chosen_new.get(domain)
    if not pick:
        return None
    ip, ms = pick
    st = {d: dict(v) for d, v in ((cfg.get("state") or {}).get("chosen") or {}).items()
          if isinstance(v, dict) and v.get("ip")}
    st[domain] = {"ip": ip, "ms": round(float(ms))}
    apply_hosts(cfg, st)
    return (ip, ms)


def apply_domain_ip(cfg, domain, ip, ms):
    st = {d: dict(v) for d, v in ((cfg.get("state") or {}).get("chosen") or {}).items()
          if isinstance(v, dict) and v.get("ip")}
    st[domain] = {"ip": ip, "ms": round(float(ms))}
    apply_hosts(cfg, st)


def _maybe_auto_retune(checks):
    if not CFG.get("auto_retune", True):
        return
    if DASH_STATE["retune_running"] or AUTO_STATE["running"]:
        return
    now = time.time()
    for key, c in checks.items():
        if c.get("ok"):
            continue
        domain = CHECK_TO_DOMAIN.get(key)
        if not domain:
            continue
        if now - AUTO_STATE["cooldown"].get(domain, 0) < AUTO_COOLDOWN:
            continue
        AUTO_STATE["cooldown"][domain] = now
        AUTO_STATE["running"] = True
        threading.Thread(target=_auto_retune_worker, args=(domain,), daemon=True).start()
        break  # 一次只跑一个，避免并发写 hosts


def _auto_retune_worker(domain):
    try:
        with AUTO_LOCK:
            if not CFG.get("auto_retune", True) or DASH_STATE["retune_running"]:
                return
            cfg = load_config()
            pcfg = cfg.get("proxy") or {}
            is_proxy = domain in _all_proxy_domains(cfg)
            if is_proxy:
                log("自动调优: %s 异常，重新探测反代上游" % domain)
                ok = retune_proxy_domain(cfg, domain)
                if ok:
                    log("自动调优: %s 完成，可用上游 %d 个" % (domain, len(ok)))
                else:
                    log("自动调优: %s 反代上游全部不可用" % domain)
            else:
                log("自动调优: %s 异常，重新测速选优" % domain)
                res = retune_hosts_domain(cfg, domain)
                if res:
                    log("自动调优: %s -> %s (%d ms)" % (domain, res[0], res[1]))
                else:
                    log("自动调优: %s 未找到可用 IP" % domain)
    except Exception as e:
        log("自动调优失败 %s: %s" % (domain, e))
    finally:
        AUTO_STATE["running"] = False
        with CHECK_LOCK:
            CHECK_CACHE["ts"] = 0.0


TUNE_LOCK = asyncio.Lock()


def _schedule_tune(coro_factory, label):
    """把调优任务排队串行执行，并维护 retune_running 状态。"""
    DASH_STATE["retune_pending"] += 1
    DASH_STATE["retune_running"] = True
    if DASH_STATE["retune_pending"] == 1:
        DASH_STATE["retune_started"] = time.time()
        DASH_STATE["retune_error"] = ""

    async def runner():
        try:
            async with TUNE_LOCK:
                try:
                    await coro_factory()
                except Exception as e:
                    DASH_STATE["retune_error"] = str(e)[:200]
                    log("%s失败: %s" % (label, e))
        finally:
            DASH_STATE["retune_pending"] -= 1
            if DASH_STATE["retune_pending"] <= 0:
                DASH_STATE["retune_pending"] = 0
                DASH_STATE["retune_running"] = False
                DASH_STATE["retune_last"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with CHECK_LOCK:
                CHECK_CACHE["ts"] = 0.0
    return asyncio.create_task(runner())


async def _task_retune_all():
    log("仪表盘: 开始重新调优")
    cfg = load_config()
    chosen, _entries = await asyncio.to_thread(update_hosts, cfg, False)
    log("仪表盘: 重新调优完成，%d 个域名" % len(chosen))


async def _task_retune_domain(domain):
    log("仪表盘: 开始单独调优 %s" % domain)
    cfg = load_config()
    pcfg = cfg.get("proxy") or {}
    is_proxy = domain in _all_proxy_domains(cfg)
    if is_proxy:
        ok = await asyncio.to_thread(retune_proxy_domain, cfg, domain)
        log("仪表盘: %s 反代上游探测完成，可用 %d 个" % (domain, len(ok)))
    else:
        res = await asyncio.to_thread(retune_hosts_domain, cfg, domain)
        if res:
            log("仪表盘: %s -> %s (%d ms)" % (domain, res[0], res[1]))
        else:
            log("仪表盘: %s 未找到可用 IP" % domain)


async def _task_toggle_group(group, enabled):
    cfg = load_config()
    if enabled:
        log("加速开关: 开启 %s，仅调优该分组域名" % group)
        chosen, entries = await asyncio.to_thread(update_hosts, cfg, False, [group])
        log("加速开关: %s 调优完成，%d 个域名，hosts 共 %d 条" % (group, len(chosen), len(entries)))
    else:
        log("加速开关: 关闭 %s，从 hosts 移除该分组" % group)
        st = {d: dict(v) for d, v in ((cfg.get("state") or {}).get("chosen") or {}).items()
              if isinstance(v, dict) and v.get("ip")}
        entries = await asyncio.to_thread(apply_hosts, cfg, st)
        log("加速开关: %s 已移除，hosts 共 %d 条" % (group, len(entries)))



async def _restart_service():
    log("仪表盘: 重启服务")
    await asyncio.sleep(0.5)
    try:
        if FROZEN:
            cmd = [sys.executable, "--daemon", "--no-hosts", "--no-browser"]
        else:
            exe = sys.executable
            if exe.lower().endswith("python.exe"):
                w = Path(exe).with_name("pythonw.exe")
                if w.exists():
                    exe = str(w)
            cmd = [exe, str(Path(__file__).resolve()), "--daemon", "--no-hosts", "--no-browser"]
        subprocess.Popen(
            cmd, cwd=str(BASE), creationflags=0x00000008 | NO_WINDOW, close_fds=True,
        )
    except Exception as e:
        log("重启失败: %s" % e)
        return
    os._exit(0)


async def _shutdown_service():
    log("仪表盘: 关闭服务，退出本地反代并结束进程")
    await asyncio.sleep(0.5)
    os._exit(0)


async def dashboard_handler(reader, writer):
    try:
        head = await read_head(reader)
        if not head:
            return
        head, rest = head
        lines = head.split(b"\r\n")
        parts = lines[0].split(b" ")
        if len(parts) < 2:
            return
        method = parts[0].decode("latin1").upper()
        target = parts[1].decode("latin1")
        headers = {}
        for line in lines[1:]:
            k, _, v = line.partition(b":")
            headers[k.strip().lower().decode("latin1")] = v.strip().decode("latin1")
        try:
            cl = int(headers.get("content-length") or 0)
        except ValueError:
            cl = 0
        body = rest
        while len(body) < cl:
            c = await reader.read(cl - len(body))
            if not c:
                break
            body += c
        body = body[:cl]
        path, _, query = target.partition("?")

        async def send(status, payload, ctype="application/json; charset=utf-8"):
            if isinstance(payload, str):
                payload = payload.encode("utf-8")
            head_bytes = ("HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n"
                          "Cache-Control: no-store\r\nConnection: close\r\n\r\n" % (status, ctype, len(payload))).encode("ascii")
            writer.write(head_bytes + payload)
            await writer.drain()

        if method == "GET" and path in ("/", "/index.html"):
            try:
                html = DASH_HTML_PATH.read_bytes()
            except Exception:
                html = b"<h1>dashboard.html missing</h1>"
            await send("200 OK", html, "text/html; charset=utf-8")
            return

        if method == "GET" and path == "/api/status":
            data = await asyncio.to_thread(build_status, CFG)
            await send("200 OK", json.dumps(data, ensure_ascii=False))
            return

        if method == "GET" and path == "/api/logs":
            n = 200
            for kv in query.split("&"):
                k, _, v = kv.partition("=")
                if k == "tail":
                    try:
                        n = max(10, min(2000, int(v)))
                    except ValueError:
                        pass
            await send("200 OK", json.dumps({"lines": tail_log(n)}, ensure_ascii=False))
            return

        if method == "POST" and path == "/api/retune":
            try:
                data = json.loads(body.decode("utf-8") or "{}")
            except Exception:
                data = {}
            domain = (data.get("domain") or "").strip().lower()
            if DASH_STATE["retune_running"]:
                await send("409 Conflict", json.dumps({"ok": False, "running": True, "message": "调优正在进行中"}))
                return
            if domain:
                _schedule_tune(lambda: _task_retune_domain(domain), "调优")
                await send("200 OK", json.dumps({"ok": True, "message": "已开始重新调优 %s" % domain}))
            else:
                _schedule_tune(_task_retune_all, "调优")
                await send("200 OK", json.dumps({"ok": True, "message": "已开始重新调优"}))
            return

        if method == "POST" and path == "/api/shutdown":
            asyncio.create_task(_shutdown_service())
            await send("200 OK", json.dumps({"ok": True, "message": "服务已关闭"}))
            return

        if method == "POST" and path == "/api/restart":
            asyncio.create_task(_restart_service())
            await send("200 OK", json.dumps({"ok": True, "message": "服务重启中"}))
            return

        if method == "POST" and path == "/api/autostart":
            try:
                data = json.loads(body.decode("utf-8") or "{}")
            except Exception:
                data = {}
            enabled = bool(data.get("enabled"))
            try:
                new_cfg = await asyncio.to_thread(set_autostart, enabled)
                CFG.clear()
                CFG.update(new_cfg)
                await send("200 OK", json.dumps({"ok": True, "autostart": enabled}))
            except Exception as e:
                await send("500 Internal Server Error", json.dumps({"ok": False, "message": str(e)[:200]}))
            return

        if method == "POST" and path == "/api/auto-retune":
            try:
                data = json.loads(body.decode("utf-8") or "{}")
            except Exception:
                data = {}
            enabled = bool(data.get("enabled"))
            with HOSTS_LOCK:
                cfg = load_config()
                cfg["auto_retune"] = enabled
                save_config(cfg)
                CFG.clear()
                CFG.update(cfg)
            await send("200 OK", json.dumps({"ok": True, "auto_retune": enabled}))
            return

        if method == "POST" and path == "/api/open-dashboard":
            try:
                data = json.loads(body.decode("utf-8") or "{}")
            except Exception:
                data = {}
            enabled = bool(data.get("enabled"))
            with HOSTS_LOCK:
                cfg = load_config()
                cfg["open_dashboard"] = enabled
                save_config(cfg)
                CFG.clear()
                CFG.update(cfg)
            await send("200 OK", json.dumps({"ok": True, "open_dashboard": enabled}))
            return

        if method == "POST" and path == "/api/open-folder":
            try:
                data = json.loads(body.decode("utf-8") or "{}")
            except Exception:
                data = {}
            target = str(data.get("target") or "")
            if target == "backup":
                path = BASE / ((CFG.get("hosts") or {}).get("backup_dir") or "hosts_backup")
            elif target == "logs":
                path = LOG_PATH.parent
            else:
                await send("400 Bad Request", json.dumps({"ok": False, "message": "未知目录"}, ensure_ascii=False))
                return
            try:
                path.mkdir(parents=True, exist_ok=True)
                if os.name == "nt":
                    os.startfile(str(path))
                await send("200 OK", json.dumps({"ok": True, "path": str(path)}, ensure_ascii=False))
            except Exception as e:
                await send("500 Internal Server Error", json.dumps({"ok": False, "message": str(e)[:160]}, ensure_ascii=False))
            return

        if method == "POST" and path == "/api/settings":
            try:
                data = json.loads(body.decode("utf-8") or "{}")
            except Exception:
                data = {}
            try:
                cfg = load_config()
                changed_restart = False
                alias_changed = False
                h = cfg.setdefault("hosts", {})
                if "timeout" in data:
                    v = float(data["timeout"])
                    if not (0.3 <= v <= 15):
                        raise ValueError("单次超时需在 0.3 ~ 15 秒之间")
                    h["timeout"] = round(v, 2)
                if "concurrency" in data:
                    v = int(data["concurrency"])
                    if not (1 <= v <= 64):
                        raise ValueError("并发数需在 1 ~ 64 之间")
                    h["concurrency"] = v
                if "refresh_hours" in data:
                    v = float(data["refresh_hours"])
                    if not (0 <= v <= 168):
                        raise ValueError("定时刷新需在 0 ~ 168 小时之间")
                    h["refresh_hours"] = round(v, 2)
                d = cfg.setdefault("dashboard", {})
                d["host"] = "127.0.0.1"
                if "dashboard_port" in data:
                    v = int(data["dashboard_port"])
                    if not (1024 <= v <= 65535):
                        raise ValueError("仪表盘端口需在 1024 ~ 65535 之间")
                    if v != int(d.get("port") or 0):
                        changed_restart = True
                    d["port"] = v
                if "dashboard_alias" in data:
                    v = str(data["dashboard_alias"] or "").strip().lower()
                    old_alias = (d.get("alias") or "").strip().lower()
                    if v:
                        if not re.match(r"^(?=.{1,253}$)[a-z0-9]([a-z0-9\-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9\-]{0,61}[a-z0-9])?)*$", v):
                            raise ValueError("自定义域名格式不合法")
                        reserved = _managed_domains(cfg) - ({old_alias} if old_alias else set())
                        if v in reserved or v == "localhost" or valid_public_ip(v):
                            raise ValueError("自定义域名不能与加速域名冲突")
                    if v != old_alias:
                        alias_changed = True
                    d["alias"] = v
                with HOSTS_LOCK:
                    save_config(cfg)
                CFG.clear()
                CFG.update(cfg)
                if alias_changed:
                    st = {k: dict(v) for k, v in ((cfg.get("state") or {}).get("chosen") or {}).items()}
                    await asyncio.to_thread(apply_hosts, cfg, st)
                msg = "设置已保存"
                if changed_restart:
                    msg = "已保存，仪表盘端口需重启服务后生效"
                elif alias_changed:
                    msg = "已保存，自定义域名已生效"
                await send("200 OK", json.dumps({"ok": True, "message": msg, "restart_needed": changed_restart}, ensure_ascii=False))
            except Exception as e:
                await send("400 Bad Request", json.dumps({"ok": False, "message": str(e)[:200]}, ensure_ascii=False))
            return

        if method == "POST" and path == "/api/acceleration":
            try:
                data = json.loads(body.decode("utf-8") or "{}")
            except Exception:
                data = {}
            group = str(data.get("group") or "").strip().lower()
            enabled = bool(data.get("enabled"))
            try:
                with HOSTS_LOCK:
                    cfg = load_config()
                    acc = cfg.get("acceleration") or {}
                    if group not in acc or not isinstance(acc[group], dict):
                        raise ValueError("未知分组: %s" % group)
                    acc[group]["enabled"] = enabled
                    save_config(cfg)
                    CFG.clear()
                    CFG.update(cfg)
            except Exception as e:
                await send("400 Bad Request", json.dumps({"ok": False, "message": str(e)[:200]}, ensure_ascii=False))
                return
            _schedule_tune(lambda: _task_toggle_group(group, enabled), "加速开关")
            await send("200 OK", json.dumps({
                "ok": True, "group": group, "enabled": enabled,
                "message": ("已开启，正在调优该分组域名" if enabled else "已关闭，正在从 hosts 移除"),
            }, ensure_ascii=False))
            return

        await send("404 Not Found", json.dumps({"ok": False, "message": "not found"}))
    except Exception:
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def _bind_server(handler, host, port, ssl=None, retries=30, delay=0.5):
    last = None
    for _ in range(retries):
        try:
            return await asyncio.start_server(handler, host, port, ssl=ssl)
        except OSError as e:
            last = e
            await asyncio.sleep(delay)
    raise last


async def async_main(cfg, startup_update=False, open_browser=True):
    global UPSTREAMS, SERVER_CTX, UPSTREAM_CTX, EXTRA_UPSTREAMS
    cfg = load_config()  # 重新读取，确保拿到启动测速后写入的最新 state
    CFG.clear()
    CFG.update(cfg)
    pcfg = cfg.get("proxy") or {}
    dcfg = cfg.get("dashboard") or {}
    UPSTREAMS = list(pcfg.get("upstream_ips") or [])
    EXTRA_UPSTREAMS = {k.lower(): list(v or []) for k, v in (pcfg.get("extra_hosts") or {}).items()}
    SERVER_CTX = _server_ctx()
    UPSTREAM_CTX = _upstream_ctx()
    host = pcfg.get("listen_host") or "127.0.0.1"
    port = int(pcfg.get("listen_port") or 443)
    hours = float((cfg.get("hosts") or {}).get("refresh_hours") or 0)

    server = await _bind_server(handle_client, host, port, ssl=SERVER_CTX)
    log("反代已启动: https://%s:%d，上游 %d 个" % (host, port, len(UPSTREAMS)))

    dash_server = None
    if dcfg.get("enabled", True):
        dhost = "127.0.0.1"
        dport = int(dcfg.get("port") or 8765)
        try:
            dash_server = await _bind_server(dashboard_handler, dhost, dport, retries=10)
            al = _alias(cfg)
            log("仪表盘已启动: http://%s:%d%s" % (dhost, dport, ("（自定义域名 http://%s:%d）" % (al, dport)) if al else ""))
        except Exception as e:
            log("仪表盘启动失败: %s" % e)

    tasks = []
    if hours > 0:
        tasks.append(asyncio.create_task(refresh_loop(cfg, hours)))
    if dash_server is not None and open_browser:
        tasks.append(asyncio.create_task(asyncio.to_thread(_open_browser_url, cfg)))
    for dom in (pcfg.get("extra_hosts") or {}):
        try:
            tasks.append(asyncio.create_task(asyncio.to_thread(retune_proxy_domain, cfg, dom.lower())))
        except Exception:
            pass
    # 先监听端口，再在后台做启动测速，避免测速耗时导致仪表盘/反代迟迟不可用
    if startup_update:
        _schedule_tune(_task_retune_all, "启动调优")
    try:
        async with server:
            await server.serve_forever()
    finally:
        if dash_server is not None:
            dash_server.close()
        for t in tasks:
            t.cancel()


# ---------------------------------------------------------------------------
# 状态
# ---------------------------------------------------------------------------

def print_status(cfg):
    print("== 配置 ==")
    print("autostart =", cfg.get("autostart"))
    print("auto_retune =", cfg.get("auto_retune"))
    print("proxy.enabled =", (cfg.get("proxy") or {}).get("enabled"))
    acc = cfg.get("acceleration") or {}
    for name in acc:
        g = acc.get(name) or {}
        print("acceleration.%s = %s (%d 个域名)" % (name, g.get("enabled"), len(g.get("domains") or [])))
    print("")

    print("== 443 监听 ==")
    pcfg = cfg.get("proxy") or {}
    host = pcfg.get("listen_host") or "127.0.0.1"
    port = int(pcfg.get("listen_port") or 443)
    try:
        with socket.create_connection((host, port), timeout=2):
            print("监听中: %s:%d" % (host, port))
    except Exception:
        print("未监听: %s:%d" % (host, port))
    print("")

    print("== hosts 标记块 ==")
    path = hosts_path(cfg)
    text = read_hosts_text(path)
    if HOSTS_BEGIN in text:
        block = text[text.find(HOSTS_BEGIN):]
        block = block[:block.find(HOSTS_END) + len(HOSTS_END)] if HOSTS_END in block else block
        print(block)
    else:
        print("(无标记块)")
    print("")

    print("== 开机自启 ==")
    try:
        r = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME], capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW)
        print("计划任务 %s: %s" % (TASK_NAME, "存在" if r.returncode == 0 else "不存在"))
    except Exception:
        print("计划任务查询失败")
    print("CA 已信任:", ca_trusted())


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main():
    global LOG_PATH
    ap = argparse.ArgumentParser(description="SteamHostPicker：hosts 优选 + 本地反代 + 加速开关 + 本地仪表盘")
    ap.add_argument("--once", action="store_true", help="只更新 hosts 并设置开机自启，不常驻")
    ap.add_argument("--dry-run", action="store_true", help="只测速并打印结果，不修改系统")
    ap.add_argument("--status", action="store_true", help="查看当前状态")
    ap.add_argument("--open", action="store_true", help="打开仪表盘页面")
    ap.add_argument("--daemon", action="store_true", help="守护模式（计划任务使用）")
    ap.add_argument("--no-hosts", action="store_true", help="跳过 hosts 更新")
    ap.add_argument("--no-proxy", action="store_true", help="不启动反代")
    ap.add_argument("--no-elevate", action="store_true", help="不自动请求管理员权限")
    ap.add_argument("--no-browser", action="store_true", help="启动时不打开仪表盘页面")
    args = ap.parse_args()

    cfg = load_config()
    LOG_PATH = BASE / (cfg.get("log_file") or "logs/steamhostpicker.log")

    if args.open:
        d = cfg.get("dashboard") or {}
        host = _alias(cfg) or "127.0.0.1"
        port = int(d.get("port") or 8765)
        url = "http://%s:%d/" % (host, port)
        try:
            import webbrowser
            webbrowser.open(url)
        except Exception:
            pass
        return 0

    if args.status:
        print_status(cfg)
        return 0

    if args.dry_run:
        chosen, _entries = update_hosts(cfg, dry_run=True)
        print_result(chosen)
        return 0

    if os.name == "nt" and not is_admin() and not args.no_elevate:
        if elevate():
            return 0
        log("未获得管理员权限，无法修改 hosts；请右键以管理员身份运行")
        return 1

    if not args.once:
        # 端口占用检查：本项目旧实例占用则结束它，其他程序占用则提示并退出
        ports = []
        pcheck = cfg.get("proxy") or {}
        if (not args.no_proxy) and pcheck.get("enabled", True):
            ports.append(int(pcheck.get("listen_port") or 443))
        dcheck = cfg.get("dashboard") or {}
        if dcheck.get("enabled", True):
            ports.append(int(dcheck.get("port") or 8765))
        busy = _free_project_ports(ports)
        if busy:
            msg = "端口被其他程序占用，无法启动: %s" % ", ".join(str(p) for p in busy)
            log(msg)
            if FROZEN and not args.no_elevate:
                try:
                    ctypes.windll.user32.MessageBoxW(None, msg, "SteamHostPicker", 0x10)
                except Exception:
                    pass
            return 1

    will_proxy = (not args.no_proxy) and (cfg.get("proxy") or {}).get("enabled", True)
    do_update = (not args.no_hosts) and bool(_enabled_groups(cfg))

    if args.once:
        if do_update:
            try:
                chosen, _entries = update_hosts(cfg, dry_run=False)
                print_result(chosen)
                log("hosts 已更新，%d 个域名" % len(chosen))
            except PermissionError as e:
                log("写入 hosts 失败（需要管理员权限）: %s" % e)
            except Exception as e:
                log("更新 hosts 出错: %s" % e)
        try:
            setup_autostart(cfg)
        except Exception as e:
            log("设置开机自启失败: %s" % e)
        return 0

    try:
        setup_autostart(cfg)
    except Exception as e:
        log("设置开机自启失败: %s" % e)

    proxy_ready = False
    if will_proxy:
        try:
            proxy_ready = ensure_certs(_all_proxy_domains(cfg))
        except Exception as e:
            log("证书生成失败: %s" % e)
            proxy_ready = False

    if proxy_ready:
        if not ca_trusted():
            if install_ca():
                log("本地 CA 已安装到受信任根")
            else:
                log("本地 CA 安装失败，Steam 可能不信任反代证书")
        try:
            asyncio.run(async_main(
                cfg,
                startup_update=do_update,
                open_browser=bool(cfg.get("open_dashboard", True)) and not args.no_browser,
            ))
        except KeyboardInterrupt:
            pass
    elif do_update:
        try:
            chosen, _entries = update_hosts(cfg, dry_run=False)
            print_result(chosen)
            log("hosts 已更新，%d 个域名" % len(chosen))
        except PermissionError as e:
            log("写入 hosts 失败（需要管理员权限）: %s" % e)
        except Exception as e:
            log("更新 hosts 出错: %s" % e)
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
