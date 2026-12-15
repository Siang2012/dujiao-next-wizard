# 独角数卡 Dujiao-Next 可视化部署向导

一行命令部署独角数卡（Dujiao-Next）自动发卡店铺：命令行给出链接，
在浏览器里填店铺名、商标、域名和支付接口，点一下自动装完。

适合想开自动发货卡密店铺、又不想手动敲命令配 nginx / Redis /
支付渠道的人。支持 USDT 收款和易支付聚合（支付宝 / 微信支付）。

## 一行命令安装

在全新 Ubuntu 22.04 / 24.04 服务器上执行（root 或免密 sudo）：

```bash
curl -fsSL https://raw.githubusercontent.com/Siang2012/dujiao-next-wizard/main/install.sh | bash
```

命令行会打印一个带一次性令牌的链接，例如
`http://1.2.3.4:18080/<token>/`，在浏览器打开填写：

- **店铺信息**：店铺名、商标 Logo 链接、域名（可选，可自动申请
  HTTPS 证书）、Telegram 联系方式、首页公告、管理员密码（可自动生成）
- **USDT 支付**：填 TRC20 / BEP20 收款钱包，自动部署 BEpusdt
  并创建对应支付渠道
- **易支付聚合**：填网关地址、商户 ID、商户密钥，勾选支付宝 /
  微信支付

点「开始部署」后页面实时显示部署日志，约 3–8 分钟完成，
给出店铺地址、后台地址和管理员密码，向导随后自动关闭。

## 特性

- 零依赖：Python 3 标准库实现向导，目标机只需 Ubuntu
- 自动安装 nginx、Redis、Dujiao-Next v1.5.2 并注册 systemd 服务
- 支付渠道自动写入：BEpusdt（USDT TRC20 / BEP20）、易支付 v1
  （支付宝 / 微信支付），回调地址按域名自动生成
- 店铺品牌、公告、联系方式部署时一并写入，开箱即用
- 安全：表单链接带随机令牌，部署完成 60 秒后向导自动退出；
  支付密钥只存目标机，不回传、不进日志
- 失败可重试：中途失败会留标记，重新提交自动清理未完成安装
- 不覆盖已有安装：`~/dujiao-next` 已存在且非向导残留时直接报错

## 注意事项

- 云厂商防火墙 / 安全组需放行向导端口（默认 TCP 18080）和 80 / 443。
- 域名需提前解析到服务器，HTTPS 证书才能申请成功；申请失败会
  明确提示并回退 http 地址。
- 令牌链接等于部署权限，不要外传。

## 常见问题

**部署完没有商品怎么办？**
进后台添加分类和商品即可，支付渠道已经建好，商品勾选渠道就能卖。

**没有域名能用吗？**
能，域名留空则用服务器 IP 访问，支付回调也按 IP 生成。

**想换端口？**
`WIZARD_PORT=8080 bash install.sh`，记得防火墙放行对应端口。

## 本地试用（不真安装）

```bash
python3 wizard.py --dry-run --port 18080
```

## 测试

```bash
python3 -m unittest discover -s tests -v
```

## 作者店铺

[AAS批发](https://shop.aaspf.top) —— Muse 邀请码等数字商品，
付款自动发货。有问题联系 Telegram：
[@aaszhpf](https://telegram.me/aaszhpf)

关键词：独角数卡、Dujiao-Next、自动发卡、卡密店铺、自动发货、
BEpusdt、USDT 收款、易支付、支付宝、微信支付、一键部署
