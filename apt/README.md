# H68K BSP 签名软件源

[软件源首页](https://rcxid.github.io/debian-h68k/) · Debian 13 Trixie · arm64

这里只发布本仓库的 `h68k-bsp`。内核仍由 Debian 提供。新镜像已在根文件系统内安装公钥、源配置和 APT 优先级规则。旧镜像按下文一次性接入。仅适用于本项目的 H68K SD 系统。

## 旧镜像接入

先核对公钥指纹和文件 SHA-256。以下命令在 H68K 的 Bash 中执行，需已安装 curl、ca-certificates。使用旧镜像时可先运行 `sudo apt install curl ca-certificates`。

- OpenPGP 公钥指纹 `F2E271EC91A4942E7E4C5464FF390094007D1498`
- ASCII 公钥文件 SHA-256 `d74a8ac560ab265d58663d416dc66975c265bec11fa98946cb529b05f8ec8a31`

```bash
(
  set -eu
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  cd "$tmp"
  url=https://rcxid.github.io/debian-h68k/
  curl -fsSLo h68k.asc "${url}h68k.asc"
  echo 'd74a8ac560ab265d58663d416dc66975c265bec11fa98946cb529b05f8ec8a31  h68k.asc' | sha256sum -c -
  sudo install -Dm644 h68k.asc /etc/apt/keyrings/h68k.asc
  sudo tee /etc/apt/preferences.d/h68k.pref >/dev/null <<'PIN'
Package: h68k-bsp
Pin: origin rcxid.github.io
Pin-Priority: 500

Package: *
Pin: origin rcxid.github.io
Pin-Priority: -1
PIN
  sudo tee /etc/apt/sources.list.d/h68k.sources >/dev/null <<'SOURCE'
Types: deb
URIs: https://rcxid.github.io/debian-h68k/
Suites: trixie
Components: main
Architectures: arm64
Signed-By: /etc/apt/keyrings/h68k.asc
SOURCE
  sudo apt-get update --error-on=any
  apt-cache policy h68k-bsp
)
```

看到来自 rcxid.github.io 的候选包后，可以先模拟安装，再升级。

```sh
apt-get -s install --only-upgrade h68k-bsp
sudo apt install --only-upgrade h68k-bsp
sudo h68k-check
```

日常使用 `sudo apt update` 和 `sudo apt upgrade` 即可。同一版本号不会自动重装。旧于 0.4.0 的系统升级后重启可能改变 DHCP 地址，请先阅读[网口说明](../packages/h68k-bsp/README.md#稳定网口地址)。Debian 13 之外的版本未验证。

## 管理与恢复

- 公钥只由此源的 Signed-By 引用。优先级规则只允许该站点提供 h68k-bsp。不要启用 trusted=yes，也不要关闭签名检查。仓库签的是索引，APT 通过索引中的 SHA-256 校验 deb。
- 如需暂停使用，移走 `/etc/apt/sources.list.d/h68k.sources` 并执行 `sudo apt update`。保留已安装的 BSP 和启动文件。
- 本站保留最新一次成功部署的快照，历史包见 [Releases](https://github.com/rcxid/debian-h68k/releases)。更新 BSP 内容时必须提升 control 中的 Version。发布切换期间如有缓存不一致请重新执行 apt update。
- GitHub Pages 的 Source 选 GitHub Actions。仓库 Secret `H68K_APT_SIGNING_KEY` 保存专用、无口令、ASCII armored 的 OpenPGP 签名私钥。只将公钥放在 apt/h68k.asc。限制能修改工作流和 main 分支的人员，私钥不得出现在日志、提交或构建产物中。
- main 上的通用镜像成功发布后，签名任务下载同次运行的 BSP，核对包名、架构和公钥，生成 Packages、Release、InRelease 和 Release.gpg。在隔离的 APT 列表中验证并下载 deb，通过后才部署。失败时原站点保持不变。个人镜像与拉取请求不发布。
- 轮换密钥前需提前通过可信渠道把新公钥发给现有设备。私钥丢失时不可仅替换网站上的公钥并期望客户端自动信任。
