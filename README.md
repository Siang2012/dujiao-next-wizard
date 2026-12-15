# 独角数卡可视化部署向导

一行命令，在浏览器里填表部署 Dujiao-Next 店铺。

## 使用（买家/部署者）

在全新 Ubuntu 22.04/24.04 服务器上执行（root 或免密 sudo）：

```bash
curl -fsSL https://raw.githubusercontent.com/Siang2012/dujiao-next-wizard/main/install.sh | bash
```

命令行会打印一个带一次性令牌的链接，例如
`http://1.2.3.4:18080/<token>/`，在浏览器打开填写：

- 店铺名、商标 Logo 链接、域名（可选，可自动申请 HTTPS）
- Telegram 联系方式、首页公告、管理员密码（可自动生成）
- 支付接口：USDT TRC20/BEP20 钱包（自动部署 BEpusdt 并建渠道）、
  易支付聚合（网关/商户 ID/密钥，支付宝/微信可选）

点「开始部署」后页面实时显示日志，完成后给出店铺地址、后台地址和
管理员密码，向导自动关闭。

注意：

- 云厂商防火墙/安全组需放行向导端口（默认 TCP 18080）和 80/443。
- 域名需提前解析到服务器，HTTPS 才能申请成功。
- 令牌链接等于部署权限，不要外传；部署完成 60 秒后向导自动退出。
- 不覆盖已有安装：`~/dujiao-next` 存在时会直接报错。

## 托管（卖家）

把 `install.sh` 和 `wizard.py` 放到任意 HTTPS 静态目录，
`install.sh` 里的 `WIZARD_BASE_URL` 改成该目录地址即可。
也可以用环境变量覆盖：

```bash
WIZARD_BASE_URL=https://example.com/wizard bash install.sh
```

## 本地试用（不真安装）

```bash
python3 wizard.py --dry-run --port 18080
```

## 测试

```bash
python3 -m unittest discover -s tests -v
```
