# H68K 的 Debian 13 Minimal 镜像开发指南

项目目标是为 Hinlink H68K（RK3568）构建可直接写入 SD 卡的 Debian 13 Trixie arm64 镜像。首版只从 SD 卡启动，保留 Debian 官方内核的 APT 升级能力。eMMC 安装留到 SD 卡方案通过验收之后。

**SD 卡测试镜像**使用 Debian 官方 6.12 arm64 内核、H68K 独立 DTB 和 Armbian 启动组件。首次启动尝试扩展 SD 根分区。已在保留 eMMC Android 的设备上验证 SD 启动，暂不支持安装到 eMMC。

两种镜像均默认进入命令行，使用上海时区、网络校时和内存日志。重启前请导出需要保留的日志。详见[基础工具与系统默认配置](rootfs/README.md#精简系统默认配置)。

## 有线网口地址

BSP 0.4.0 在默认网络配置下为缺少永久地址的两个 RTL8125B 端口按板级序列号和 PCIe 端口生成稳定 MAC，四个有线口使用 MAC 作为 DHCPv4 客户端标识。首次启用后 **原 IP 可能改变**，请在路由器查询新租约。升级前可查看[预览、退出和验证方法](packages/h68k-bsp/README.md#稳定网口地址)。

## 查看设备状态

BSP 0.5.0 在项目锁定的 SD 引导器上默认启用 [KASLR 硬件种子](bootloader/README.md#kaslr-调查)，支持 APT 内核更新和回退脚本。无需重刷卡，详见 [升级和救援](packages/h68k-bsp/README.md#kaslr-与启动救援)。

BSP 0.4.3 调整 [APT 定时任务的网络等待](packages/h68k-bsp/README.md#apt-定时任务)，避免已有网口联网时仍等待 30 秒。

BSP 0.4.2 增加 [GPU 检测与可选 Mesa 安装说明](packages/h68k-bsp/README.md#gpu-与可选-mesa)。Minimal 镜像不预装 Mesa 或桌面，未安装 Mesa 不会触发告警。

BSP 0.4.1 默认使用 `loglevel=4`，减少控制台输出，仍可用 `sudo dmesg` 查看内核日志。新增 SD 错误计数、PCIe 链路、根文件系统日志、KASLR 和 NTP 检查。已在 XFS 实机从 0.4.0 升级并重启验证。

BSP 0.3.1 起，使用 `sudo h68k-info` 查看板型、温度、系统版本、网口和下次启动内核。使用 `sudo h68k-check` 检查 SD 启动文件、驱动与失败服务。两个命令只读，详见[检查范围与退出码](packages/h68k-bsp/README.md#只读诊断)。

## BSP 在线升级

本仓库通过 [GitHub Pages](https://rcxid.github.io/debian-h68k/) 发布 Debian 13 arm64 签名 APT 源，仅提供 `h68k-bsp`。集成该源的新镜像通过 `sudo apt update`、`sudo apt upgrade` 更新。旧镜像先按[公钥校验和接入步骤](apt/README.md)配置。

## 快速开始

已通过临时 boot.scr 启动 sd-7-1 的用户可直接安装 Release 中的 BSP deb，保留 SD 上的数据和 eMMC Android。详见[原地升级、救援和内核回退](packages/h68k-bsp/README.md)。

### 不接串口，直接用 SSH 登录

**用公开镜像**。烧录后、第一次通电前，把 SD 卡的 FAT32 分区 BOOT 重新挂载。在根目录放两个纯文本文件，`username.txt` 写用户名，`authorized_keys` 写 OpenSSH 公钥，每行一把。只提供公钥时默认用户名为 `h68k`。macOS 示例（按实际挂载路径修改，使用自己的 .pub 文件）：

```sh
printf '%s\n' vision > /Volumes/BOOT/username.txt
cp ~/.ssh/id_ed25519.pub /Volumes/BOOT/authorized_keys
diskutil eject /Volumes/BOOT
```

**手动打包时预置**。打开 [Run workflow](https://github.com/rcxid/debian-h68k/actions/workflows/check.yml)，选择 main，填写 `username` 和 `authorized_keys`，后者粘贴公钥全文。下载 `h68k-personal-<提交号>` 并解开外层 ZIP。定制版跳过 Release，但公开仓库的 Actions 参数、日志和产物仍可能对他人可见。只输入公钥，绝不能输入私钥或密码。不要把定制镜像发给其他用户。

接上网线开机，在路由器 DHCP 租约中查找主机名 `h68k` 的地址。用填写的用户名登录，以下地址仅作示例：

```sh
ssh -i ~/.ssh/id_ed25519 vision@192.168.1.100
sudo -i
```

首次导入成功后 root 密码保持锁定，管理员支持免密 sudo。没有有效公钥时保留串口配置方式。详见 [首次登录约定](rootfs/README.md)。

### 镜像下载与自动发布

从 [GitHub Releases](https://github.com/rcxid/debian-h68k/releases) 的双镜像测试版 Assets 任选一个版本。建议优先使用已在旧版实机验证过的 ext4，XFS 待板测。两者共用 FAT32 启动方案和 BSP，根分区格式不同。XFS 版下载 `debian-13-h68k-arm64-xfs.img.xz`，下文校验和写卡时将文件名中的 ext4 换为 xfs。ext4 版下载 `debian-13-h68k-arm64-ext4.img.xz` 和同名 `.sha256` 文件。配套的 `.img.json` 记录源码提交、内核和分区信息。请勿选择 GitHub 自动生成的 Source code 压缩包。

打开 [H68K Debian 13 工作流](https://github.com/rcxid/debian-h68k/actions/workflows/check.yml)，选择 main 上成功的运行，或选择 **Run workflow → main**。main 推送和手动运行会生成 SD 镜像，拉取请求仅检查 DTB、BSP、扩容保护和 U-Boot。main 的通用镜像成功打包后，工作流会复核提交号、SHA-256 和 XZ 完整性，随后自动发布预发布版。新标签格式为 `YYYYMMDD-HHMMSS`（北京时间），取 ext4 与 XFS 两份压缩镜像中较晚的生成时间。清单的 `generated_at` 记录 Unix 秒。已有同名 Release 时追加运行 ID 和尝试次数，历史标签保持不变。

**下载并烧录**。在下载目录运行 `shasum -a 256 -c debian-13-h68k-arm64-ext4.img.xz.sha256`。校验通过后，用支持 XZ 的写卡工具把 `debian-13-h68k-arm64-ext4.img.xz` 写入整张空闲 SD 卡。写入会覆盖卡上所有数据，请先备份并确认设备。使用上面的免串口配置，或连接串口 ttyS2、1500000 8N1 设置 root 密码。详见 [SD 镜像与扩容验收](image/README.md)。

也可从 Actions 下载 `h68k-sd-<提交号>`（保留 14 天），此时需先解开外层 ZIP。

**下载根文件系统**。选择 `h68k-rootfs-<提交号>`，解压后运行 `sha256sum -c debian-13-h68k-arm64-rootfs.sha256`。产物保留 7 天。归档需要在后续镜像组装步骤解包，不能直接烧卡。详见 [Rootfs 构建和首次登录](rootfs/README.md)。

解压 DTB 后在产物目录运行 `sha256sum -c SHA256SUMS`，macOS 可用 `shasum -a 256 -c SHA256SUMS`。其中 `manifest.txt` 记录 Armbian 提交和 DTC 版本，CI 还会追加仓库提交号和 Debian 源码包版本。校验和只覆盖 DTB。

### Debian 13 本地构建

在项目根目录执行。仅安装依赖需要管理员权限。当前步骤支持在非 ARM64 主机运行。

```sh
sudo apt-get update
sudo apt-get install --no-install-recommends gcc clang lld make patch device-tree-compiler \
    libdigest-sha-perl linux-source-6.12 shellcheck xz-utils ca-certificates curl python3 libarchive-tools dpkg
make source
make check
make verify
make uboot
make verify-uboot
make bsp
make verify-bsp
```

| 入口 | 行为 |
| --- | --- |
| `make source` | 从 /usr/src/linux-source-6.12.tar.xz 解出 Rockchip DTSI、绑定头文件及输入事件头文件到 work/ |
| `make lint` | 对构建脚本执行 ShellCheck 和 Bash 语法检查 |
| `make dtb` | 校验上游文件散列，在临时副本打补丁，编译并检查通过后写入 output/ |
| `make check` | 依次执行 lint 和 dtb |
| `make verify` | 使用 fdtget 重新检查 output/rk3568-hinlink-h68k.dtb |
| `make uboot` | 下载并校验固定版本的 Armbian H68K 启动包，提取到 output/uboot/ |
| `make verify-uboot` | 离线复核 FIT、boot.scr 环境和 SD 布局，运行异常输入测试 |
| `make bsp` | 重新构建设备树并生成 output/h68k-bsp_0.5.0_arm64.deb |
| `make verify-bsp` | 解包测试升级、回退与失败保护，需要先运行 make bsp |
| `sudo make rootfs` | 在原生 ARM64 Debian 13 上使用已生成的 BSP 构建根文件系统，另需 mmdebstrap 等工具 |
| `make verify-rootfs` | 校验压缩归档、软件包清单和启动所需文件 |
| `sudo make image` | 基于已构建的 Rootfs 和 U-Boot 组装 ext4 和 XFS 两个镜像、分别校验并模拟扩容 |
| `make verify-image` | 检查镜像 SHA-256 和 XZ 完整性 |

详见 [U-Boot 启动链与 SD 布局](bootloader/README.md) 和 [BSP 安装与升级](packages/h68k-bsp/README.md)。

已有源码树时可以跳过提取，执行 `make check KERNEL_SRC=/path/to/linux-source-6.12`。也可用 `make source KERNEL_ARCHIVE=/path/to/linux-source-6.12.tar.xz` 指定 Debian 源码归档。日常 CI 跟随 Debian 13 的 6.12 更新。复现历史版本时使用第 1 节的固定输入和干净目录。

### 开发进度

- [x] 建立 Makefile、[板级配置](config/board.conf)、[构建脚本](scripts/build-dtb.sh)、[检查脚本](scripts/verify-dtb.sh) 和 GitHub Actions 配置。
- [x] 保存 [Armbian 原始 DTS](dts/upstream/rk3568-hinlink-h68k.dts) 和 [PCIe 总线号候选补丁](dts/patches/0001-fix-pcie-bus-number.patch)。保留上游版权和许可证。更新上游时同时更新提交和 SHA-256，复核补丁及二进制属性。
- [x] 提交 f912672 已在 GitHub ARM64 Runner 完成 DTB 编译和属性检查。
- [x] 固定 U-Boot、DDR 和 ATF 输入，静态检查 SD 布局与 boot.scr 支持。
- [x] 提交 84004b4 已在 GitHub ARM64 Runner 通过 U-Boot 和 DTB 检查。
- [x] 构建 h68k-bsp 和内核升级 Hook，使用临时目录测试启动脚本更新与回退。
- [x] 接入 Debian 13 Minimal 根文件系统构建、initramfs 模块检查和归档校验。
- [x] sd-7-1 使用临时 boot.scr 启动后原地升级至 BSP 0.2.0，验证 SSH 登录、自动扩容和正式脚本重启。
- [x] 同一台 H68K 上逐口接线，四个有线接口均能通过 DHCP 获取 IP。end1 实测 1 Gbps 全双工，四口 MAC 在一次热重启前后保持一致。
- [ ] 验证双 2.5G 速率、四口并发吞吐、冷启动 MAC 稳定性、APT 跨 ABI 更新与 rollback.txt 回退。
- [ ] [MT7921 固件与无线监管数据库](rootfs/README.md#mt7921) 已加入构建清单，待实机验证无线初始化和联网。
- [x] 实现 `make image` 和 SD 镜像工作流，生成 IMG.XZ、校验和及清单。

## 1. 选型和版本基线

| 组件 | 选择 |
| --- | --- |
| 用户空间 | Debian 13 arm64，mmdebstrap 的 minbase 变体，加 systemd-sysv、udev、initramfs-tools、ca-certificates 和必要的网络组件 |
| 内核 | 安装 [linux-image-arm64](https://packages.debian.org/trixie/linux-image-arm64) 元包，跟随 trixie、trixie-updates 和 trixie-security，不锁定 ABI |
| 设备树 | 固定 [Armbian H68K DTS](https://github.com/armbian/build/blob/ed9bce463bcd215cc865993a57aba0e067cfaccd/patch/kernel/archive/rockchip64-6.18/dt/rk3568-hinlink-h68k.dts)，使用 Debian 同版本的 DTSI 和绑定头文件编译 |
| 启动链 | 复用 [固定的 Armbian H68K 启动包](bootloader/armbian.json)，独立于 Debian 内核更新 |
| 板级包 | 自建 h68k-bsp，管理设备树、启动配置生成器和升级 Hook |
| 网络 | 使用 systemd-networkd，支持 SSH 公钥或串口首次配置。首版不预设 WAN/LAN、桥接、转发、NAT 或管理面板 |

### 离线验证输入

以下版本用于复现本次检查。实际发版时从经 APT 验签的仓库解析候选版本，重新跑检查，在构建清单记录包版本和散列。历史包下架时可按版本查 [Debian Snapshot](https://snapshot.debian.org/)。

| 文件或包 | 版本或提交 | SHA-256 |
| --- | --- | --- |
| rk3568-hinlink-h68k.dts | ed9bce463bcd215cc865993a57aba0e067cfaccd | `c3b2b913d7e61a83f473bb2a9fb13e3042f8959310c3d22128823aa377af0003` |
| [linux-source-6.12](https://packages.debian.org/trixie/linux-source-6.12) | 6.12.122-1 | `3472bf028ae51e39ff3459b7154f1d1cfd0fed40b9f51e5da980cc96c234ccbc` |
| linux-image-6.12.122+deb13-arm64 | 6.12.122-1 | `38ed37c64600197d536b267dd11c650868f08c473b0a9b0c20b9ad90931c6911` |
| [firmware-realtek](https://packages.debian.org/trixie/firmware-realtek) | 20250410-2 | `925755a9b0891c7dc39bbb73d28ab8f7193d37303b5022e8bc9d458b9b4aaa4e` |

## 2. 四个网口的驱动链

以下配置来自 Debian arm64 内核包中的 `/boot/config-6.12.122+deb13-arm64`。y 表示内建，m 表示模块。表中的端口按电气连接区分，不能据此推断机壳丝印、Linux 接口名或 MAC 地址顺序。

| 端口 | DTS 连接 | 6.12 内核配置（省略 CONFIG_ 前缀） |
| --- | --- | --- |
| 千兆 A | gmac0 → mdio0 地址 0，复位 GPIO2_D3 | STMMAC_ETH=m、STMMAC_PLATFORM=m、DWMAC_ROCKCHIP=m、MDIO_BUS=m、REALTEK_PHY=m |
| 千兆 B | gmac1 → mdio1 地址 0，复位 GPIO1_B0 | 同上，两路各自探测 PHY |
| 2.5G A | pcie3x1，复位 GPIO3_A4，PCI ID 10ec:8125 | PCIE_ROCKCHIP_DW_HOST=y、PCIE_DW_HOST=y、PHY_ROCKCHIP_SNPS_PCIE3=m、R8169=m |
| 2.5G B | pcie3x2 使用一条 lane，复位 GPIO2_D0，PCI ID 10ec:8125 | 同上，两个控制器均须成功建链 |

- 千兆口采用通用 Clause 22 PHY 描述。Armbian 修复记录中的板子使用 RTL8211F，实际批次需读取 PHY ID。保留 [I2S 引脚修复](https://github.com/armbian/build/commit/8d798fc74dee2d27f533566a2ceab355152da713)，仅复用 SCLKTX、LRCKTX、SDI0、SDO0，避免音频驱动占用 GPIO1_B0。加载音频驱动后也要测试。
- 两路 GMAC 均保持 `phy-mode = "rgmii-id"`，保留 [删除额外收发延迟的修复](https://github.com/armbian/build/commit/ed9bce463bcd215cc865993a57aba0e067cfaccd)。原提交涉及 Armbian 的 MAC 驱动补丁，不可由此推断 Debian 驱动也有同样问题。
- PCIe 3.0 PHY 的 `data-lanes = <1 2>` 用于拆分两条链路。先检查两个 PCI 端点是否枚举，再检查 r8169 绑定。端点缺失时先查 PHY、时钟、复位、电源与时序，安装网卡驱动无法解决未枚举的问题。
- 在 Debian 软件源启用 `main non-free-firmware`，显式安装 firmware-realtek。包内有 rtl_nic 目录下的 rtl8125a-3、rtl8125b-1、rtl8125b-2、rtl8125bp-2、rtl8125d-1、rtl8125d-2 固件。由驱动按芯片修订版选择，核对启动日志中的请求。首版不引入 r8125 DKMS。

### 二进制交叉检查

在同一内核包的 `usr/lib/modules/6.12.122+deb13-arm64/kernel/drivers/` 下解压模块，核对了下列内容。

| 模块 | 检查结果 |
| --- | --- |
| dwmac-rk.ko.xz | 匹配 rockchip,rk3568-gmac，依赖 stmmac 和 stmmac-platform，两者都在包内 |
| realtek.ko.xz | 含 RTL8211F 和 RTL8211F-VD 千兆 PHY 驱动 |
| phy-rockchip-snps-pcie3.ko.xz | 匹配 rockchip,rk3568-pcie3-phy |
| r8169.ko.xz | 匹配 `pci:v000010ECd00008125sv*sd*bc*sc*i*`，声明的 8125 固件 a-3、b-2、d-1 均在上述固件包中 |

内核包中未找到 H68K 专用 DTB。已确认四口所需的主要驱动随官方内核提供，驱动匹配仍取决于实机 PHY ID、PCIe 枚举和芯片修订版。

## 3. DTS 编译结果与候选适配

**方案 A 可以进入 SD 卡原型阶段。** 本次在 macOS arm64 上用 Clang 预处理、DTC 1.7.2 编译和反编译。Debian 两个内核相关 deb 和固件包的 SHA-256 均与所下载的 Debian Packages 索引一致。使用同版 linux-source-6.12 中的 rk3568.dtsi、rk356x-base.dtsi、引脚定义和头文件，未引入 Armbian 的内核补丁。

| 输入 | DTB 字节数 | DTC 结果 |
| --- | ---: | --- |
| 原始 Armbian DTS | 63,480 | 生成成功，2 条 pci_device_bus_num 告警 |
| 应用仓库内 PCIe 候选补丁 | 63,480 | 生成成功，0 条告警 |

两个 PCIe 控制器在 Debian 的 rk3568.dtsi 中分属 PCI domain 1 和 2，但各自的 bus-range 都是 0 至 15。上游板级 DTS 的两个根端口地址分别编码了总线 16 和 32。建议以两个域各自的总线 0 进行首轮板测，保留原版作为对照。改动只涉及下表两处，不改变主控的 domain、bus-range、供电和复位配置。

| 节点 | 上游 reg | 候选 reg |
| --- | --- | --- |
| /pcie@fe270000/pcie@0,0 | `<0x00100000 0 0 0 0>` | `<0x00000000 0 0 0 0>` |
| /pcie@fe280000/pcie@0,0 | `<0x00200000 0 0 0 0>` | `<0x00000000 0 0 0 0>` |

反编译两份 DTB 后，均确认 fe2a0000 和 fe010000 的 GMAC 已启用，保持 rgmii-id，无额外 tx_delay、rx_delay。fe270000 和 fe280000 两个 PCIe 主控均启用，每个一条 lane，各有一个 pci10ec,8125 子节点。fe8c0000 的 PHY 已启用并保留 `<1 2>`。核对 I2S1 的 pinctrl 引用后确认没有占用 GPIO1_B0。

同版内核源码还显示以下行为，路径均相对于 linux-source-6.12。

- `drivers/net/ethernet/stmicro/stmmac/dwmac-rk.c` 在 RGMII_ID 分支调用 `set_to_rgmii(bsp_priv, 0, 0)`。RTL8211F 侧的处理见 `drivers/net/phy/realtek/realtek_main.c`。
- `drivers/phy/rockchip/phy-rockchip-snps-pcie3.c` 读取 data-lanes，RK3568 分支在发现大于 1 的 lane 值时启用拆分。
- `drivers/pci/controller/dwc/pcie-dw-rockchip.c` 匹配 rockchip,rk3568-pcie，在释放复位前自行等待 100 ms，未读取 `rockchip,init-delay-ms`。不能依赖修改这个属性调时序。
- `drivers/net/ethernet/realtek/r8169_main.c` 中未找到对 `realtek,led-data` 的直接读取。指示灯表现和数据传输要分别验收。

本轮仅做静态检查和 DTB 编译，未运行 dtbs_check、启动内核或连接实板。零告警不能证明 PCIe 子节点已关联到真实端点，也不能证明旧版板子的千兆时序正常。实测时检查 PCI sysfs 设备的 of_node 关联、驱动绑定和传输质量，记录原版与候选版差异。

### 在 Debian 13 上复现

在干净目录内执行，需有 curl、cpp、device-tree-compiler、xz-utils 和 kmod。以下下载命令以已启用 arm64 和 non-free-firmware 的 Debian 环境为例。下载后先对照第 1 节检查 SHA-256。若换用新 ABI，同步更换包名、版本号和 config 路径。

```sh
set -eu
rev=ed9bce463bcd215cc865993a57aba0e067cfaccd
abi=6.12.122+deb13-arm64
curl -fL "https://raw.githubusercontent.com/armbian/build/$rev/patch/kernel/archive/rockchip64-6.18/dt/rk3568-hinlink-h68k.dts" -o h68k.dts
apt download linux-source-6.12=6.12.122-1 "linux-image-$abi:arm64=6.12.122-1" firmware-realtek=20250410-2
sha256sum *.deb h68k.dts
for pkg in *.deb; do dpkg-deb -x "$pkg" root; done
tar -xf root/usr/src/linux-source-6.12.tar.xz
K=linux-source-6.12
cpp -nostdinc -undef -D__DTS__ -x assembler-with-cpp \
    -I"$K/include" -I"$K/arch/arm64/boot/dts/rockchip" h68k.dts -o h68k.pp
dtc -I dts -O dtb -o h68k.dtb h68k.pp
dtc -I dtb -O dts -o check.dts h68k.dtb
grep -E '^CONFIG_(DWMAC_ROCKCHIP|STMMAC_ETH|STMMAC_PLATFORM|REALTEK_PHY|R8169|PCIE_ROCKCHIP_DW_HOST|PHY_ROCKCHIP_SNPS_PCIE3)=' "root/boot/config-$abi"
find root/usr/lib/modules -type f \( -name 'dwmac-rk.ko*' -o -name 'realtek.ko*' -o -name 'r8169.ko*' -o -name 'phy-rockchip-snps-pcie3.ko*' \) -exec modinfo {} \;
find root/usr/lib/firmware -name 'rtl8125*'
```

在同一目录生成候选副本，确认 diff 只有上述两处。使用同一套工具编译对照。

```sh
sed -E 's/reg = <0x00[12]00000 0 0 0 0>/reg = <0x00000000 0 0 0 0>/' h68k.dts > candidate.dts
diff -u h68k.dts candidate.dts || test "$?" -eq 1
cpp -nostdinc -undef -D__DTS__ -x assembler-with-cpp \
    -I"$K/include" -I"$K/arch/arm64/boot/dts/rockchip" candidate.dts -o candidate.pp
dtc -I dts -O dtb -o candidate.dtb candidate.pp
dtc -I dtb -O dts -o candidate-check.dts candidate.dtb
```

## 4. SD 卡启动和升级设计

### 镜像布局

1. 使用 Linux 构建环境。macOS 上用 Linux 虚拟机或具备所需块设备能力的容器。首选原生 arm64，跨架构构建需准备 QEMU 用户态模拟。后续将下载、设备树、启动组件、根文件系统、BSP、镜像组装和验收拆成独立步骤。
2. GPT 分区，首分区从 16 MiB 开始。以实际 U-Boot 打包方式核对各段偏移、长度及 GPT 边界。参考 Armbian 的 `radxa-e25-rk3568_defconfig` 和 `spl-blobs`，还需核对板级补丁及 extlinux 扫描顺序。确认 U-Boot 能加载 Debian arm64 内核的实际压缩格式，必要时在同步阶段生成可启动 Image。
3. 第一分区 FAT32 挂载到 `/boot/firmware`，大小为 512 MiB，用两套内核、initramfs、DTB 和一次更新的临时文件实测容量。第二分区 ext4 或 XFS 挂载到 `/`，Debian 自主管理其中的 `/boot`。fstab 和内核根参数使用 UUID，不能依赖 mmcblk 编号。首次扩容只允许操作已确认属于启动 SD 卡的根分区。
4. SD 卡对应 sdmmc0，DTS 中别名为 mmc1。sdhci 对应 eMMC，首版不写入 eMMC 或 SPI。检查 `lsinitramfs` 输出，确保包含 SD 控制器、供电、GPIO、I2C、ext4、XFS 和依赖。已查到 MMC_DW_ROCKCHIP、MMC_DW、GPIO_ROCKCHIP、I2C_RK3X、REGULATOR_RK808、REGULATOR_FIXED_VOLTAGE、EXT4_FS 均为模块。必要时在 initramfs-tools 显式添加模块。不能假设构建机的硬件探测结果适用于目标板。
5. 输出压缩镜像、SHA-256、BSP deb 和版本清单。投产前验证镜像分区、引导文件、软件源、串口登录和首次启动凭据策略。测试工具放入单独的调试镜像或按需安装。

### DTB 所有权和回退

- 将上游原始 DTS 及许可证放在 `dts/upstream/`，本地差异保存在 `dts/patches/`。BSP 包把编译好的 DTB 安装在根文件系统的 `/usr/lib/h68k-bsp/dtb/<修订号>/`，随包提供校验清单。仅 BSP 升级或显式切换板型时改变默认 DTB。保留已知可用的启动副本。
- 只有 `h68k-update-boot` 负责同步 FAT 分区并生成启动脚本。禁止同时启用会重写同一启动脚本的工具。特别要核对 [u-boot-menu 的查找顺序](https://manpages.debian.org/trixie/u-boot-menu/u-boot-update.8.en.html)，默认规则可能优先选择内核附带的版本目录。
- 在 `/etc/kernel/postinst.d/`、`/etc/kernel/postrm.d/` 和 `/etc/initramfs/post-update.d/` 触发同一个加锁、可重复执行的同步程序。初次构建在挂好目标分区后显式执行一次。使用 Debian 版本比较，处理内核安装、删除、仅刷新 initramfs 和重复调用。
- 写入前检查挂载点、目标分区 UUID、可写性、剩余空间和输入文件。按代创建独立目录，先写文件、校验散列并刷盘，最后替换启动脚本。输入不完整时保留旧启动脚本并报告失败。FAT 断电恢复仍需测试。旧内核包和 `/lib/modules/<ABI>` 也要防止被自动清理，否则只有启动文件无法完整回退。
- 同一 6.12 系列更新复用已验证 DTB。跨系列内核先完成重新编译和板测，再切换默认项。日常通过 APT 更新，若普通 upgrade 暂缓安装依赖新 ABI 包的元包，应检查 APT 计划。使用 BOOT/rollback.txt 选择上一版，暂不承诺无人值守自动回滚。

FAT 根目录的 boot.scr 通过 load 依次加载 h68k/下对应短目录中的 uInitrd、board.dtb、Image，再调用 booti。sd-7-1 临时脚本已在保留 Android 的设备上启动 Debian 6.12.122，根分区扩展至 57 GiB，四个网口均枚举。升级至 BSP 0.2.0 后，实机执行 `update-initramfs -u`，Hook 自动更新 uInitrd 和 boot.scr，启动目录从 aa972e49 切换到 ba9133ec，Image 和 board.dtb 逐字节不变。重启后 SSH 恢复，根分区仍在 SD 卡上。此次测试仅涉及同一内核 ABI。

固定使用显式 FDT 路径。串口参数取自 DTS 的 serial2，板测时核对 Linux 设备名。内核包更新后同时检查启动脚本、实际加载路径和运行中设备树的属性。U-Boot 可能修改 chosen、内存或 MAC 地址，运行时 FDT 的哈希不必等于磁盘文件。

## 5. 实施顺序和验收条件

1. **构建基线**。固定输入，生成 DTB、h68k-bsp、最小根文件系统及 SD 镜像。在 Linux CI 复跑第 3 节，记录 DT 编译告警，加入 DT schema 检查。对生成的镜像只读挂载，检查分区边界、启动脚本各路径和散列。
2. **SD 启动**。串口从 BootROM 后的首条可见日志开始记录。分别在 eMMC 为空和已有系统时确认实际引导来源。用 `findmnt /`、`findmnt /boot/firmware`、`lsblk -f` 和 `cat /proc/cmdline` 确认内核及根分区来自目标 SD 卡。确认能登录、冷启动、重启及首次扩容。
3. **四口映射**。逐一插拔网线，每个硬件批次记录板号、端口丝印、设备路径、PHY ID 或 PCI revision、接口名和 MAC。核对两路 GMAC、两个 10ec:8125 端点和四个独立 MAC。检查重启后地址和映射是否稳定。未验证前不按 eth0 至 eth3 指定用途。
4. **链路质量**。每次单独接入一个被测口，验证 DHCP、网关和双向传输。千兆口先协商到 1000 Mb/s，2.5G 口使用支持 2500 Mb/s 的对端。每口双向各测至少 60 秒，记录吞吐和前后计数差。检查 CRC、丢包、掉线和 DMA 超时，再做四口并发、冷启动和热重启复测。只在百兆下通过不能验收。
5. **升级和回退**。在 SD 测试卡上执行真实的内核 ABI 升级，核对新内核和 initramfs、DTB 哈希及每个启动项。启动新内核确认 `uname -r`、运行时 DT 属性和四口回归，再用 rollback.txt 选择上一个内核验证回退。另测 FAT 未挂载、空间不足、缺 DTB、仅更新 initramfs 和清理旧内核的路径。
6. **后续 eMMC**。SD 方案验收后单独开发安装器。要求明确识别源盘和目标、确认覆盖范围、生成独立 UUID、重写 fstab 与启动项、校验引导区，拔卡后验证独立启动。保留 SD 救援路径。

调试环境可安装 pciutils、ethtool、iperf3、device-tree-compiler。示例命令中的接口、源地址和对端由现场填写。

```sh
uname -r
lspci -nnk -d 10ec:8125
ip -br link
journalctl -k -b | grep -Ei 'stmmac|dwmac|mdio|rtl8211|pcie|r8169|firmware|reset|dma'
dtc -I fs -O dts -o /tmp/running.dts /sys/firmware/devicetree/base
ethtool -i "$IFACE"
ethtool "$IFACE"
ethtool -S "$IFACE" > /tmp/stats-before
iperf3 -B "$LOCAL_IP" -c "$PEER_IP" -t 60
iperf3 -B "$LOCAL_IP" -c "$PEER_IP" -t 60 -R
ethtool -S "$IFACE" > /tmp/stats-after
diff -u /tmp/stats-before /tmp/stats-after
```

如果不同批次需要不同 DTB，将差异作为独立补丁管理，通过 `/etc/default/h68k` 和串口启动脚本显式选择。确认有稳定硬件标识之前不自动判型。
