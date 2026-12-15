#!/usr/bin/env python3
"""Dujiao-Next visual deployment wizard.

Run on a fresh Ubuntu 22.04/24.04 server (root or passwordless sudo).
It prints a one-time browser URL; the operator fills in shop name, logo,
domain and payment settings, then deployment runs with live logs.

Zero dependencies: Python 3.9+ standard library only.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import secrets
import shutil
import sqlite3
import string
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

VERSION = "v1.5.2"
TOKEN = secrets.token_urlsafe(24)
STATE = {"phase": "form", "logs": [], "result": None, "error": None}
LOCK = threading.Lock()


def log(msg: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    with LOCK:
        STATE["logs"].append(line)


# ---------------------------------------------------------------- validation

DOMAIN_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9-]+\.)+[a-z]{2,}$", re.I)
TRC20_RE = re.compile(r"^T[1-9A-HJ-NP-Za-km-z]{33}$")
EVM_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")


def validate(form: dict) -> list[str]:
    errors = []
    if not form.get("shop_name", "").strip():
        errors.append("店铺名不能为空")
    domain = form.get("domain", "").strip()
    if domain and not DOMAIN_RE.match(domain):
        errors.append("域名格式不正确（例如 shop.example.com，不要带 http://）")
    logo = form.get("logo_url", "").strip()
    if logo and not logo.startswith(("http://", "https://", "/")):
        errors.append("商标 Logo 请填 http(s) 图片链接")
    trc = form.get("usdt_trc20", "").strip()
    if trc and not TRC20_RE.match(trc):
        errors.append("USDT TRC20 钱包地址格式不正确（应以 T 开头，34 位）")
    bep = form.get("usdt_bep20", "").strip()
    if bep and not EVM_RE.match(bep):
        errors.append("USDT BEP20 钱包地址格式不正确（应以 0x 开头，42 位）")
    if form.get("epay_enabled"):
        for key, label in [("epay_gateway", "易支付网关"),
                           ("epay_merchant_id", "易支付商户 ID"),
                           ("epay_merchant_key", "易支付商户密钥")]:
            if not form.get(key, "").strip():
                errors.append(f"已启用易支付，{label}不能为空")
        gw = form.get("epay_gateway", "").strip()
        if gw and not gw.startswith(("http://", "https://")):
            errors.append("易支付网关应以 http:// 或 https:// 开头")
        for key, label in [("epay_fee", "易支付费率"),
                           ("epay_min", "易支付最低金额")]:
            raw = form.get(key, "").strip()
            if raw:
                try:
                    if float(raw) < 0:
                        raise ValueError
                except ValueError:
                    errors.append(f"{label}请填不小于 0 的数字")
    pw = form.get("admin_password", "")
    if pw and len(pw) < 8:
        errors.append("管理员密码至少 8 位（留空则自动生成）")
    if pw and any(c in pw for c in '"\'\\\n\r'):
        errors.append("管理员密码不能包含引号、反斜杠或换行")
    return errors


def gen_password(n: int = 16) -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(n))
        if (any(c.isupper() for c in pw) and any(c.islower() for c in pw)
                and any(c.isdigit() for c in pw)):
            return pw


# ------------------------------------------------------------------- helpers

def run(cmd, *, sudo=False, check=True, capture=False, env=None, cwd=None):
    if sudo and os.geteuid() != 0:
        cmd = ["sudo", "-n"] + cmd
    log("$ " + " ".join(cmd[:6]) + (" ..." if len(cmd) > 6 else ""))
    proc = subprocess.run(
        cmd, cwd=cwd, env={**os.environ, **(env or {})},
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
        text=True,
    )
    if capture and proc.stdout:
        for line in proc.stdout.splitlines()[-30:]:
            log("  " + line)
    if check and proc.returncode != 0:
        raise RuntimeError(f"命令失败 ({proc.returncode}): {' '.join(cmd[:4])}")
    return proc


def public_ip() -> str:
    for url in ("https://ifconfig.me", "https://api.ipify.org"):
        try:
            with urllib.request.urlopen(url, timeout=4) as r:
                ip = r.read().decode().strip()
                if re.match(r"^\d+\.\d+\.\d+\.\d+$", ip):
                    return ip
        except Exception:
            pass
    return "127.0.0.1"


def blob_json(obj) -> bytes:
    """Dujiao-Next JSON columns must be sqlite BLOB, not TEXT."""
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


# ---------------------------------------------------------------- deployment

def deploy(form: dict, dry_run: bool = False) -> dict:
    home = Path.home()
    install_dir = home / "dujiao-next"
    domain = form.get("domain", "").strip().lower()
    host = domain or public_ip()
    scheme = "https" if (domain and form.get("https")) else "http"
    base_url = f"{scheme}://{host}"
    admin_password = form.get("admin_password") or gen_password()
    admin_path = "/dj-" + secrets.token_hex(4)

    if dry_run:
        log("[dry-run] 跳过真实安装，只验证表单与计划")
        return {"shop_url": base_url + "/", "admin_url": base_url + admin_path,
                "admin_user": "admin", "admin_password": admin_password,
                "dry_run": True}

    if install_dir.exists():
        if (install_dir / ".wizard-incomplete").exists():
            log("检测到上次未完成的部署，清理后重试...")
            run(["systemctl", "stop", "dujiao-next"], sudo=True,
                check=False, capture=True)
            shutil.rmtree(install_dir)
        else:
            raise RuntimeError(
                f"{install_dir} 已存在，不覆盖已有安装；如需重装请先手动删除")
    arch = os.uname().machine
    asset = {"x86_64": "Linux_x86_64", "aarch64": "Linux_arm64",
             "arm64": "Linux_arm64"}.get(arch)
    if not asset:
        raise RuntimeError(f"不支持的 CPU 架构: {arch}")

    env = {"DEBIAN_FRONTEND": "noninteractive"}
    log("安装依赖 (nginx, redis, curl, python3)...")
    run(["apt-get", "update", "-qq"], sudo=True, env=env, capture=True)
    pkgs = ["nginx", "redis-server", "curl", "tar", "openssl",
            "ca-certificates", "python3"]
    if form.get("usdt_trc20") or form.get("usdt_bep20"):
        pkgs.append("docker.io")
    if domain and form.get("https"):
        pkgs += ["certbot", "python3-certbot-nginx"]
    run(["apt-get", "install", "-y", "-qq"] + pkgs, sudo=True, env=env, capture=True)
    run(["systemctl", "enable", "--now", "redis-server"], sudo=True, capture=True)
    if "docker.io" in pkgs:
        run(["systemctl", "enable", "--now", "docker"], sudo=True, capture=True)

    tarball = f"dujiao-next_{VERSION}_{asset}.tar.gz"
    url = (f"https://github.com/dujiao-next/dujiao-next/releases/download/"
           f"{VERSION}/{tarball}")
    log(f"下载 Dujiao-Next {VERSION} ({asset})...")
    run(["curl", "-fSL", "-o", f"/tmp/{tarball}", url], capture=True)
    install_dir.mkdir(parents=True)
    (install_dir / ".wizard-incomplete").write_text("incomplete\n")
    run(["tar", "-xzf", f"/tmp/{tarball}", "-C", str(install_dir)])
    (install_dir / "dujiao-next").chmod(0o755)
    for d in ("db", "logs", "uploads"):
        (install_dir / d).mkdir(exist_ok=True)

    log("生成配置与密钥...")
    cfg = (install_dir / "config.yml.example").read_text()
    secrets_map = {
        "app.secret_key": secrets.token_hex(32),
        "jwt.secret": secrets.token_hex(32),
        "user_jwt.secret": secrets.token_hex(32),
    }
    lines, section, out = cfg.splitlines(), "", []
    for line in lines:
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*:", line):
            section = line.split(":")[0]
        key = line.strip().split(":")[0] if ":" in line else ""
        full = f"{section}.{key}"
        if full in secrets_map:
            line = re.sub(r"(:\s*)\S+", r"\g<1>" + secrets_map[full], line)
        elif full == "server.host":
            line = re.sub(r"(:\s*)\S+", r"\g<1>127.0.0.1", line)
        elif full == "server.mode":
            line = re.sub(r"(:\s*)\S+", r"\g<1>release", line)
        elif full == "bootstrap.default_admin_username":
            line = re.sub(r"(:\s*)\S+", r'\g<1>"admin"', line)
        elif full == "bootstrap.default_admin_password":
            line = re.sub(r"(:\s*)\S+",
                          lambda m: m.group(1) + json.dumps(admin_password), line)
        elif full == "web.admin_path":
            line = re.sub(r'(:\s*)"\S+"',
                          lambda m: m.group(1) + json.dumps(admin_path), line)
        out.append(line)
    (install_dir / "config.yml").write_text("\n".join(out) + "\n")
    (install_dir / "config.yml").chmod(0o600)

    user = os.environ.get("SUDO_USER") or os.environ.get("USER") or "root"
    unit = f"""[Unit]
Description=Dujiao-Next
After=network.target redis-server.service
Wants=redis-server.service

[Service]
Type=simple
User={user}
WorkingDirectory={install_dir}
ExecStart={install_dir}/dujiao-next
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
"""
    Path("/tmp/dujiao-next.service").write_text(unit)
    run(["cp", "/tmp/dujiao-next.service",
         "/etc/systemd/system/dujiao-next.service"], sudo=True)
    run(["systemctl", "daemon-reload"], sudo=True)
    run(["systemctl", "enable", "--now", "dujiao-next"], sudo=True, capture=True)

    log("配置 nginx...")
    server_name = domain or "_"
    nginx_conf = f"""server {{
    listen 80;
    server_name {server_name};
    client_max_body_size 10m;
    location / {{
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }}
}}
"""
    Path("/tmp/dujiao-nginx.conf").write_text(nginx_conf)
    run(["cp", "/tmp/dujiao-nginx.conf",
         "/etc/nginx/sites-available/dujiao-next"], sudo=True)
    run(["ln", "-sf", "/etc/nginx/sites-available/dujiao-next",
         "/etc/nginx/sites-enabled/dujiao-next"], sudo=True)
    run(["rm", "-f", "/etc/nginx/sites-enabled/default"], sudo=True)
    run(["nginx", "-t"], sudo=True, capture=True)
    run(["systemctl", "restart", "nginx"], sudo=True, capture=True)

    log("等待服务启动...")
    for _ in range(30):
        try:
            with urllib.request.urlopen(
                    "http://127.0.0.1:8080/api/v1/public/config", timeout=3):
                break
        except Exception:
            time.sleep(2)
    else:
        raise RuntimeError("Dujiao-Next 未在 60 秒内启动，请查 journalctl -u dujiao-next")
    log("服务已启动")

    if domain and form.get("https"):
        log("申请 HTTPS 证书 (certbot)...")
        proc = run(["certbot", "--nginx", "-d", domain, "--non-interactive",
                    "--agree-tos", "--register-unsafely-without-email",
                    "--redirect"], sudo=True, capture=True, check=False)
        if proc.returncode != 0:
            log("WARN: HTTPS 证书申请失败（域名解析可能未生效），"
                "先用 http 地址，解析生效后可手动重跑 certbot")
            scheme = "http"
            base_url = f"http://{host}"

    log("写入店铺设置与支付渠道...")
    bepusdt_token = None
    if form.get("usdt_trc20") or form.get("usdt_bep20"):
        bepusdt_token = deploy_bepusdt(form)

    write_shop_settings(install_dir, form, base_url, bepusdt_token)
    run(["systemctl", "restart", "dujiao-next"], sudo=True, capture=True)
    time.sleep(3)
    (install_dir / ".wizard-incomplete").unlink(missing_ok=True)

    log("部署完成")
    return {"shop_url": base_url + "/", "admin_url": base_url + admin_path,
            "admin_user": "admin", "admin_password": admin_password}


def deploy_bepusdt(form: dict) -> str | None:
    """Start BEpusdt in Docker; return its API token parsed from first-run logs."""
    data_dir = Path.home() / "bepusdt-data"
    data_dir.mkdir(exist_ok=True)
    first_wallet = form.get("usdt_trc20") or form.get("usdt_bep20")
    log("部署 BEpusdt (USDT 收款)...")
    run(["docker", "rm", "-f", "bepusdt"], sudo=True, check=False, capture=True)
    run(["docker", "run", "-d", "--name", "bepusdt", "--restart", "unless-stopped",
         "-p", "127.0.0.1:8081:8080",
         "-v", f"{data_dir}:/var/lib/bepusdt",
         "-e", f"WALLET_ADDRESS={first_wallet}",
         "-e", "TZ=Asia/Shanghai",
         "v03413/bepusdt:latest"], sudo=True, capture=True)
    token = None
    for _ in range(30):
        time.sleep(2)
        proc = run(["docker", "logs", "bepusdt"], sudo=True,
                   check=False, capture=True)
        m = re.search(r"对接令牌[:：]\s*(\S+)", proc.stdout or "")
        if m:
            token = m.group(1)
            break
    if not token:
        log("WARN: 未能从 BEpusdt 日志解析 API 令牌，USDT 渠道将不自动创建，"
            "请登录 BEpusdt 后台手动对接")
        return None
    # Ensure both wallets exist in bep_wallet (second network included).
    db = data_dir / "sqlite.db"
    for _ in range(15):
        if db.exists():
            break
        time.sleep(2)
    if db.exists():
        con = sqlite3.connect(str(db))
        now = int(time.time())
        for trade_type, addr, name in [
                ("usdt.trc20", form.get("usdt_trc20"), "USDT-TRC20"),
                ("usdt.bep20", form.get("usdt_bep20"), "USDT-BEP20")]:
            if not addr:
                continue
            exists = con.execute(
                "select 1 from bep_wallet where trade_type=? and address=?",
                (trade_type, addr)).fetchone()
            if not exists:
                con.execute(
                    "insert into bep_wallet(name,status,address,match_addr,"
                    "trade_type,other_notify,remark,created_at,updated_at) "
                    "values(?,1,?,?,?,'','',?,?)",
                    (name, addr, addr.lower(), trade_type, now, now))
        con.commit()
        con.close()
    return token


def write_shop_settings(install_dir: Path, form: dict, base_url: str,
                        bepusdt_token: str | None) -> None:
    db_path = install_dir / "db" / "dujiao.db"
    for _ in range(15):
        if db_path.exists():
            break
        time.sleep(2)
    con = sqlite3.connect(str(db_path))
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    shop_name = form["shop_name"].strip()
    logo = form.get("logo_url", "").strip()
    telegram = form.get("telegram", "").strip()
    site_config = {
        "brand": {"site_name": shop_name, "site_url": base_url,
                  "site_icon": logo, "site_logo": logo},
        "contact": {"telegram": telegram, "whatsapp": ""},
        "support": {"telegram": telegram, "whatsapp": ""},
        "currency": form.get("currency", "CNY"),
    }
    con.execute(
        "insert into settings(key,value_json) values('site_config',?) "
        "on conflict(key) do update set value_json=excluded.value_json",
        (blob_json(site_config),))
    announcement = form.get("announcement", "").strip()
    if announcement:
        con.execute(
            "insert into settings(key,value_json) values('home_announcement',?) "
            "on conflict(key) do update set value_json=excluded.value_json",
            (blob_json({"enabled": True, "type": "info",
                        "title": {"zh-CN": announcement},
                        "content": {"zh-CN": announcement},
                        "start_at": "", "end_at": ""}),))

    def add_channel(name, provider, channel, config, fee=0, min_amount=0):
        con.execute(
            "insert into payment_channels(name,icon,provider_type,channel_type,"
            "interaction_mode,fee_rate,fixed_fee,min_amount,max_amount,"
            "hide_amount_out_range,payment_roles,member_levels,payment_types,"
            "config_json,is_active,sort_order,created_at,updated_at) "
            "values(?,'',?,?,'redirect',?,0,?,0,0,?,?,?,1,0,?,?)",
            (name, provider, channel, fee, min_amount,
             blob_json(["guest", "user"]), blob_json([]),
             blob_json([channel]), blob_json(config), now, now))

    if bepusdt_token:
        for trade_type, addr, name in [
                ("usdt.trc20", form.get("usdt_trc20"), "USDT (TRC20)"),
                ("usdt.bep20", form.get("usdt_bep20"), "USDT (BEP20)")]:
            if addr:
                add_channel(name, "bepusdt", "bepusdt", {
                    "auth_token": bepusdt_token, "fiat": "CNY",
                    "gateway_url": "http://127.0.0.1:8081",
                    "notify_url": base_url + "/api/v1/payments/callback",
                    "return_url": base_url + "/pay",
                    "order_mode": "one_time", "trade_type": trade_type})
                log(f"已创建支付渠道: {name}")
    if form.get("epay_enabled"):
        gateway = form["epay_gateway"].strip()
        if not gateway.endswith("/"):
            gateway += "/"
        for channel, name in [("alipay", "支付宝"), ("wxpay", "微信支付")]:
            if form.get(f"epay_{channel}"):
                add_channel(name, "epay", channel, {
                    "epay_version": "v1", "gateway_url": gateway,
                    "merchant_id": form["epay_merchant_id"].strip(),
                    "merchant_key": form["epay_merchant_key"].strip(),
                    "notify_url": base_url + "/api/v1/payments/callback",
                    "return_url": base_url + "/pay"},
                    fee=float(form.get("epay_fee") or 0),
                    min_amount=float(form.get("epay_min") or 0))
                log(f"已创建支付渠道: {name}")
    con.commit()
    con.close()


# -------------------------------------------------------------------- web UI

FORM_HTML = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>独角数卡部署向导</title>
<style>
body{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
background:#f5f6fa;margin:0;padding:24px;color:#222}
.card{max-width:640px;margin:0 auto;background:#fff;border-radius:16px;
padding:28px;box-shadow:0 4px 24px rgba(0,0,0,.08)}
h1{font-size:22px;margin:0 0 4px} .sub{color:#888;font-size:13px;margin-bottom:20px}
h2{font-size:15px;margin:24px 0 10px;border-left:4px solid #6c5ce7;padding-left:8px}
label{display:block;font-size:13px;color:#555;margin:12px 0 4px}
input[type=text],input[type=password],input[type=url],select{width:100%;
box-sizing:border-box;padding:10px 12px;border:1px solid #ddd;border-radius:8px;
font-size:14px}
.hint{font-size:12px;color:#999;margin-top:3px}
.check{display:flex;align-items:center;gap:8px;font-size:14px;color:#333;
margin:10px 0}
button{width:100%;margin-top:26px;padding:14px;border:0;border-radius:10px;
background:#6c5ce7;color:#fff;font-size:16px;cursor:pointer}
.err{background:#fff1f0;border:1px solid #ffccc7;border-radius:8px;
padding:12px;font-size:13px;color:#a8071a;margin-bottom:16px}
</style></head><body><div class="card">
<h1>独角数卡部署向导</h1>
<div class="sub">填写后点击开始部署，约 3–8 分钟。部署期间不要关闭服务器。</div>
__ERRORS__
<form method="post" action="/__TOKEN__/deploy">
<h2>店铺信息</h2>
<label>店铺名 *</label>
<input type="text" name="shop_name" required placeholder="例如：AAS批发" value="__SHOP_NAME__">
<label>商标 Logo 图片链接</label>
<input type="url" name="logo_url" placeholder="https://example.com/logo.png" value="__LOGO_URL__">
<div class="hint">没有可留空，部署后在后台上传。</div>
<label>域名（可选）</label>
<input type="text" name="domain" placeholder="shop.example.com" value="__DOMAIN__">
<div class="hint">需先把域名解析到这台服务器；留空则用服务器 IP 访问。</div>
<label class="check"><input type="checkbox" name="https" value="1"> 自动申请 HTTPS 证书（需域名已解析）</label>
<label>Telegram 联系方式</label>
<input type="text" name="telegram" placeholder="https://telegram.me/yourchannel" value="__TELEGRAM__">
<label>首页公告</label>
<input type="text" name="announcement" placeholder="欢迎光临，有问题请联系客服" value="__ANNOUNCEMENT__">
<label>管理员密码</label>
<input type="password" name="admin_password" placeholder="留空自动生成">
<h2>支付接口：USDT（可选）</h2>
<label>USDT TRC20 收款钱包</label>
<input type="text" name="usdt_trc20" placeholder="T..." value="__TRC20__">
<label>USDT BEP20 收款钱包</label>
<input type="text" name="usdt_bep20" placeholder="0x..." value="__BEP20__">
<div class="hint">填了就会自动部署 BEpusdt 收款服务并创建对应渠道。</div>
<h2>支付接口：易支付聚合（可选）</h2>
<label class="check"><input type="checkbox" name="epay_enabled" value="1"> 启用易支付</label>
<label>网关地址</label>
<input type="url" name="epay_gateway" placeholder="https://pay.example.com/" value="__EPAY_GW__">
<label>商户 ID</label>
<input type="text" name="epay_merchant_id" value="__EPAY_ID__">
<label>商户密钥</label>
<input type="password" name="epay_merchant_key">
<label class="check"><input type="checkbox" name="epay_alipay" value="1" checked> 支付宝</label>
<label class="check"><input type="checkbox" name="epay_wxpay" value="1"> 微信支付</label>
<label>费率 %（展示用）</label>
<input type="text" name="epay_fee" placeholder="0">
<label>最低金额（元）</label>
<input type="text" name="epay_min" placeholder="0">
<button type="submit">开始部署</button>
</form></div></body></html>"""

STATUS_HTML = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>部署中</title><style>
body{font-family:-apple-system,"PingFang SC",sans-serif;background:#111;color:#ddd;
margin:0;padding:24px}.card{max-width:760px;margin:0 auto}
pre{background:#1c1c22;border-radius:12px;padding:18px;white-space:pre-wrap;
font-size:13px;line-height:1.6;min-height:300px}
.ok{background:#e6fffb;color:#006d75;border-radius:12px;padding:18px}
.err{background:#fff1f0;color:#a8071a;border-radius:12px;padding:18px}
a{color:#6c5ce7}</style></head><body><div class="card">
<h2 id="title">正在部署...</h2><div id="box"></div><pre id="log"></pre>
<script>
async function poll(){
  const r=await fetch('/__TOKEN__/status'); const s=await r.json();
  document.getElementById('log').textContent=s.logs.join('\\n');
  if(s.phase==='done'){
    document.getElementById('title').textContent='部署完成';
    const x=s.result;
    document.getElementById('box').innerHTML='<div class="ok">店铺地址：<a href="'+x.shop_url+'">'+x.shop_url+'</a><br>后台地址：<a href="'+x.admin_url+'">'+x.admin_url+'</a><br>管理员账号：'+x.admin_user+'<br>管理员密码：<b>'+x.admin_password+'</b><br>请立即保存，部署向导即将关闭。</div>';
    return;
  }
  if(s.phase==='error'){
    document.getElementById('title').textContent='部署失败';
    document.getElementById('box').innerHTML='<div class="err">'+s.error+'</div>';
    return;
  }
  setTimeout(poll,1500);
}
poll();
</script></div></body></html>"""


def render_form(errors=None, values=None) -> bytes:
    values = values or {}
    err_html = ""
    if errors:
        err_html = '<div class="err">' + "<br>".join(
            html.escape(e) for e in errors) + "</div>"
    page = FORM_HTML.replace("__ERRORS__", err_html).replace("__TOKEN__", TOKEN)
    for key, marker in [("shop_name", "__SHOP_NAME__"), ("logo_url", "__LOGO_URL__"),
                        ("domain", "__DOMAIN__"), ("telegram", "__TELEGRAM__"),
                        ("announcement", "__ANNOUNCEMENT__"),
                        ("usdt_trc20", "__TRC20__"), ("usdt_bep20", "__BEP20__"),
                        ("epay_gateway", "__EPAY_GW__"),
                        ("epay_merchant_id", "__EPAY_ID__")]:
        page = page.replace(marker, html.escape(values.get(key, ""), quote=True))
    return page.encode()


class Handler(BaseHTTPRequestHandler):
    dry_run = False

    def log_message(self, *args):  # keep secrets out of access logs
        pass

    def _send(self, body: bytes, ctype="text/html; charset=utf-8", code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == f"/{TOKEN}/":
            self._send(render_form())
        elif path == f"/{TOKEN}/status":
            with LOCK:
                payload = json.dumps(STATE, ensure_ascii=False).encode()
            self._send(payload, "application/json")
        elif path == f"/{TOKEN}/progress":
            self._send(STATUS_HTML.replace("__TOKEN__", TOKEN).encode())
        else:
            self._send(b"not found", "text/plain", 404)

    def do_POST(self):
        path = urlparse(self.path).path
        if path != f"/{TOKEN}/deploy":
            self._send(b"not found", "text/plain", 404)
            return
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8", "replace")
        form = {k: v[0] for k, v in parse_qs(raw).items()}
        errors = validate(form)
        if errors:
            self._send(render_form(errors, form))
            return
        with LOCK:
            if STATE["phase"] == "deploying":
                self._send(render_form(["部署已在进行中"], form))
                return
            STATE["phase"] = "deploying"
        threading.Thread(target=self._deploy, args=(form,), daemon=True).start()
        self.send_response(303)
        self.send_header("Location", f"/{TOKEN}/progress")
        self.end_headers()

    def _deploy(self, form):
        try:
            result = deploy(form, dry_run=self.dry_run)
            with LOCK:
                STATE["phase"] = "done"
                STATE["result"] = result
            log("向导将在 60 秒后关闭")
            threading.Timer(60, lambda: os._exit(0)).start()
        except Exception as exc:  # noqa: BLE001 - report to operator
            log(f"ERROR: {exc}")
            with LOCK:
                STATE["phase"] = "error"
                STATE["error"] = str(exc)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Dujiao-Next visual deployment wizard")
    parser.add_argument("--port", type=int, default=18080)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--dry-run", action="store_true",
                        help="validate the form only, do not install anything")
    args = parser.parse_args(argv)
    Handler.dry_run = args.dry_run
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    ip = public_ip()
    print("=" * 60)
    print("独角数卡部署向导已启动，请在浏览器打开下面的链接填写：")
    print(f"  http://{ip}:{args.port}/{TOKEN}/")
    print("提示：如打不开，请在云厂商防火墙/安全组放行 TCP "
          f"{args.port} 端口。链接含一次性令牌，不要外传。")
    print("=" * 60, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
