# Debian 13 Minimal 根文件系统

构建目标是供后续 SD 镜像组装使用的 ARM64 系统目录归档。它不包含分区表、引导区和按卡生成的启动菜单。

## 构建和下载

在 GitHub Actions 的 main 分支运行中下载 `h68k-rootfs-<提交号>`。本地可在原生 ARM64 Debian 13 临时构建机运行下列命令，需有创建挂载命名空间的权限。先按主文档安装 BSP 构建依赖。

```sh
sudo apt-get install --no-install-recommends mmdebstrap debian-archive-keyring util-linux mount xz-utils
make source
make bsp verify-bsp
sudo make rootfs
make verify-rootfs
```

- `output/debian-13-h68k-arm64-rootfs.tar.xz` 保存系统树、数字属主、ACL 和扩展属性。
- `output/debian-13-h68k-arm64-rootfs.packages` 按行列出包名、版本和架构。仓库跟随 Debian 13 的正式更新，重复构建可能选中新版包。
- `output/debian-13-h68k-arm64-rootfs.sha256` 校验以上两个文件。

构建器使用 mmdebstrap minbase，按 [包清单](packages.list) 从 trixie、trixie-updates 和 trixie-security 的 main 与 non-free-firmware 安装依赖。内核通过 linux-image-arm64 元包更新，保留 initramfs-tools 和本地 h68k-bsp。显式写入 [SD 启动模块](modules)，重建 initramfs 后核对模块清单。网卡驱动从根文件系统加载。首版仅接受 6.12 系列和未压缩的 ARM64 Image。

## 精简系统默认配置

- 内置 `lsusb`、`lspci`、`iw`、`rfkill`、`wpa_supplicant`、`wpa_cli`、`curl` 和 `vim.tiny`。保留 systemd-networkd，全局 wpa_supplicant 服务默认不自启。无线认证和获取地址需自行配置。
- 默认进入 `multi-user.target`。保留 systemd-timesyncd 网络校时，RTC 使用 UTC。构建前可修改 [timezone](timezone) 中的时区名称，默认 Asia/Shanghai。现有设备可用 `sudo timedatectl set-timezone Etc/UTC` 切换到 UTC。
- journald 使用内存，目标上限 32 MiB，单文件 4 MiB。重启后日志丢失，排查故障时先用 `sudo journalctl -b > boot.log` 导出。要恢复 Debian 默认行为，可移走 `/etc/systemd/journald.conf.d/60-h68k.conf` 后重启。
- 构建时校验 machine-id 为空、D-Bus 使用同一标识、无预置 SSH 主机密钥或随机种子。镜像中不包含任何设备专属 MAC。BSP 在每次启动时按[稳定网口地址策略](../packages/h68k-bsp/README.md#稳定网口地址)生成运行时配置。

## 首次启动约定

- 首选 [SSH 公钥初始化](../README.md)。首次启动时 h68k-provision.service 在 ssh.service 和 serial-getty@ttyS2.service 前检查 /boot/firmware。username.txt 可省略，默认 h68k。自定义用户名以小写字母开头，最多 31 个字符，可含小写字母、数字、下划线和短横线，不可使用 root、现有用户或同名组。
- authorized_keys 仅接受普通 OpenSSH 公钥，每行一把，不支持带命令或来源限制的选项。推荐 Ed25519，支持 CRLF。成功后写入新用户的 ~/.ssh/authorized_keys，删除初始化标记和 BOOT 下的两个输入文件。重启不会再次导入。以后直接编辑该用户的 authorized_keys。
- 新用户没有可用密码，通过 sudo -i 管理系统。拥有对应私钥就能获得管理员权限，首次启动前请保管好 SD 卡。没有公钥时，串口 ttyS2、1500000 8N1 可设置本机 root 密码。公钥无效时可先修正 BOOT 文件再重启。串口设密成功后不再自动导入。
- 四个以太网口由 systemd-networkd 管理，按 eth* 和 en* 匹配，使用 DHCPv4 和 IPv6 RA。DNS 使用 systemd-resolved。没有固定 IP、转发或桥接。首次建议只接一个口，用 `networkctl` 和 `ip -br address` 确认地址。
- SSH 主机密钥在启动 ssh.service 前由本机生成。只接受公钥，不允许密码登录。通用镜像不带任何授权密钥。

## 下阶段集成

将归档以 root 权限解到空的 ext4 或 XFS 根分区，保留数字 UID/GID、文件权限、符号链接、ACL 与扩展属性。挂载 FAT32 启动分区后再写入 fstab 和 /etc/h68k/boot.conf，按 [BSP 集成说明](../packages/h68k-bsp/README.md) 生成 boot.scr并核对分区 UUID。Rootfs 构建期间不启用 UUID 绑定，不向宿主启动分区写入任何内容。

CI 的 Rootfs 任务只在 main 推送或手动选择 main 时运行，使用一次性 ARM64 容器并为 mmdebstrap 授予挂载能力。校验覆盖归档内容和软件包，板上串口、网络及 APT 内核升级仍需实测。

## MT7921

镜像包含 `firmware-mediatek` 和 `wireless-regdb`。构建时检查 mt7921e 模块，归档时检查 MT7961 固件、无线监管数据库及签名。未安装无线网卡的设备仍可使用有线网络。镜像不预设无线凭据。

旧镜像若出现 mt7921e 加载 WIFI_RAM_CODE_MT7961_1.bin 或 WIFI_MT7961_patch_mcu_1_2_hdr.bin 失败、regulatory.db 缺失，可通过有线连接执行以下命令。安装成功后重启。

```sh
sudo apt update
sudo apt install firmware-mediatek wireless-regdb
sudo reboot
```

重启后用 `ip -br link` 查看无线接口，用 `sudo dmesg | grep -Ei 'mt7921|regulatory.db|MT7961'` 检查固件加载情况。加入有密码的无线网络还需配置 wpa_supplicant 或 iwd。无需重刷 SD 卡或升级 BSP。

## 默认语言环境

ext4 和 XFS 镜像共用 `/etc/locale.conf`，默认 `LANG=C.UTF-8`，不设置全局 `LC_ALL`。PAM 通过 `/etc/default/locale` 链接读取该配置。SSH 不接收客户端的 LANG 和 LC_*，保留 COLORTERM 和 NO_COLOR。无需安装 locales 包。已安装的系统不会随 BSP 升级自动更改这些设置。
