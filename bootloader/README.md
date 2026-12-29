# H68K SD 启动链

首版使用 Armbian 为 H68K 打包的 U-Boot。通过 [armbian.json](armbian.json) 固定 deb 地址、SHA-256、源码提交、固件版本和两个原始文件的写入位置。仅解包，不运行安装脚本，不向 Debian 根文件系统添加 Armbian 软件源。

## 复现

在项目根目录运行，需要 Python 3、curl、CA 证书、bsdtar 和 fdtget。

```sh
make uboot
make verify-uboot
```

也可使用相同 SHA-256 的本地包，例如 `make uboot UBOOT_DEB=/path/to/h68k.deb`。上游清理历史版本后，应使用归档副本，或审核新版后更新锁文件。不要自动回退到未固定的最新版。首次基线通过 HTTPS 获取并对照 [Armbian Trixie arm64 索引](https://apt.armbian.com/dists/trixie/main/binary-arm64/Packages.gz) 校验散列，未独立验证仓库签名。

[准备脚本](../scripts/uboot.py) 读取包元数据和编译配置，检查 DDR、SPL 和 BL31 版本标识、FIT 默认配置和 8 个载荷的 SHA-256，解析 U-Boot 自用 DTB 的 SD 别名与 SPL 启动顺序，检查内置环境中的 extlinux 扫描命令。输出到 `output/uboot/`，包括下表两个文件、layout.json 和 SHA256SUMS。复验还运行 [异常输入测试](../tests/test_uboot.py)。散列检查不能代替签名验证或实机启动。

## 固定基线

- 包名为 linux-u-boot-hinlink-h68k-current，版本 26.11.6。包内元数据指向 [Radxa U-Boot 39cd993](https://github.com/radxa/u-boot/tree/39cd993e5d6296635438e84f4576b3a9bf76f86e)，分支 next-dev-v2024.10。实际版本字符串为 2017.09，不能用分支名推导主线版本。
- [Armbian 板级配置](https://github.com/armbian/build/blob/ed9bce463bcd215cc865993a57aba0e067cfaccd/config/boards/hinlink-h68k.csc) 选用 radxa-e25-rk3568_defconfig 和 spl-blobs。[Rockchip 公共配置](https://github.com/armbian/build/blob/ed9bce463bcd215cc865993a57aba0e067cfaccd/config/sources/families/include/rockchip64_common.inc) 选择 rk3568_ddr_1560MHz_v1.21.bin 和 rk3568_bl31_v1.44.elf。包内 DDR 和 BL31 标识与之相符。
- 包元数据列出两个补丁目录。重建源码时重点复核 [FIT 对 u-boot.dtb 的依赖修复](https://github.com/armbian/build/blob/ed9bce463bcd215cc865993a57aba0e067cfaccd/patch/u-boot/legacy/u-boot-radxa-rk35xx/fix-u-boot-itb-dependency-on-u-boot-dtb.patch) 和 [GPT 探测修复](https://github.com/armbian/build/blob/ed9bce463bcd215cc865993a57aba0e067cfaccd/patch/u-boot/legacy/u-boot-radxa-rk35xx-v2024.10/fix-part-efi-gpt-crash-on-unformatted-storage.patch)。这些链接是研究基线，包的元数据不足以证明每个补丁实际应用。当前复用二进制，未从源码重编。

## SD 镜像组装约定

按每扇区 512 字节计算。下列 LBA 均相对于整张 SD 卡起点。与包内 platform_install.sh 的双文件分支一致，SPL 配置中的 0x4000 也对应 LBA 16384。

| 文件 | 起始 LBA | 字节偏移 | 本版长度 | 内容 |
| --- | ---: | ---: | ---: | --- |
| idbloader.img | 64 | 32,768 | 317,440 | RKNS 头、DDR 初始化、SPL |
| u-boot.itb | 16384 | 8,388,608 | 1,664,512 | U-Boot、6 个 ATF 段、U-Boot 控制 DTB |

当前只在内存模拟前 16 MiB 的排布与回读，不写入任何块设备。后续组装器应先核对 GPT 主表结束位置、分区边界和散列，再按 layout.json 写入普通镜像文件并回读。第一分区从 LBA 32768 开始，FAT32，设置 GPT legacy BIOS bootable 属性以便该版本的 `part list -bootable` 识别。保留盘尾备份 GPT。不能将 16 MiB 的空白模拟区整体覆盖到已有 GPT 的镜像上。

## boot.scr 与实机验证

1. SPL 控制设备树中 SD 排在 eMMC 前面。U-Boot 自用设备树为 Radxa E25，mmc1 指向 fe2b0000，mmc0 指向 fe310000。默认 boot_targets 先扫描 usb0，再扫描 mmc1、nvme0、nvme1、mmc0 等。BootROM 先选中哪个介质仍须实测，首测拔掉 USB 存储并确认串口日志中的实际启动来源。
2. 同一路径中先扫描 extlinux，再扫描 boot.scr.uimg 和 boot.scr。新镜像只发布 FAT 根目录 boot.scr，显式加载每代 H68K 的 board.dtb。不要替换 FIT 里的控制 DTB。
3. BSP 检查 Debian 内核的 ARM64 Image 魔数，封装 uInitrd 后通过 booti 启动。sd-7-1 临时脚本实测成功，原 extlinux 失败原因尚未定位。
4. U-Boot 包的配置与环境均标注 115200，Linux DTS 使用 serial2:1500000n8。不同阶段可能采用不同速率，现场分别测试 115200 和 1500000 8N1。bootdelay 为 0，不能依赖倒计时打断。验证能看到 boot.scr、内核、initramfs、H68K DTB 的加载路径以及 Linux 板型，再做四口回归。

## KASLR 调查

**结论：可在 U-Boot 交接阶段尝试修复，尚未实机启用。** 保留 [armbian.json](armbian.json) 锁定的 Armbian 26.11.6 引导组件、Debian 官方内核和现有 APT 升级流程。当前设备可以正常启动，但本次启动没有启用内核地址空间布局随机化。BSP 0.4.1 的 `h68k-check` 保留该告警，仅此一项告警时退出码为 1。

### 实机与源码证据

- **Linux 启动阶段**。H68K 上的 Debian `6.12.122+deb13-arm64` 启用了 `CONFIG_RANDOMIZE_BASE=y`。命令行未指定 `nokaslr`，启动日志明确报告 `KASLR disabled due to lack of seed`。本机 CPU 特性未列出 RNDR。Linux 后续可用 `rockchip-rng`，但此时已经错过内核地址随机化的时机。
- **内核读取规则**。Debian 6.12 源码 `arch/arm64/kernel/pi/kaslr_early.c` 中，`get_kaslr_seed()` 读取并清零设备树 `/chosen/kaslr-seed`。需要 8 字节非零值，取不到有效值时 `kaslr_early_init()` 尝试 CPU RNDR。仅检查启动后的设备树无法推断引导器交接时的属性值。
- **引导器硬件支持**。当前 U-Boot 配置已启用 `CONFIG_DM_RNG`、`CONFIG_RNG_ROCKCHIP` 和 `CONFIG_ROCKCHIP_CRYPTO_V2`。实包 FIT 内的控制设备树中，`rng@fe388000` 状态为 `okay`，兼容串为 `rockchip,cryptov2-rng`，可对应到 [Rockchip RNG 驱动](https://github.com/radxa/u-boot/blob/39cd993e5d6296635438e84f4576b3a9bf76f86e/drivers/rng/rockchip_rng.c#L191)。尚未在 U-Boot 阶段实测硬件读取成功。
- **交接路径**。`boot.scr` 调用 `booti` 后，[Linux 启动准备](https://github.com/radxa/u-boot/blob/39cd993e5d6296635438e84f4576b3a9bf76f86e/arch/arm/lib/bootm.c#L233) 进入 [FDT 处理流程](https://github.com/radxa/u-boot/blob/39cd993e5d6296635438e84f4576b3a9bf76f86e/common/image-fdt.c#L615)。锁定版本的 [fdt_chosen()](https://github.com/radxa/u-boot/blob/39cd993e5d6296635438e84f4576b3a9bf76f86e/common/fdt_support.c#L355) 在启用 `CONFIG_BOARD_RNG_SEED` 时写入的是 `rng-seed`，单独打开该选项不能满足上述 `kaslr-seed` 读取规则。[board_rng_seed()](https://github.com/radxa/u-boot/blob/39cd993e5d6296635438e84f4576b3a9bf76f86e/arch/arm/mach-rockchip/board.c#L1246) 在硬件读取失败后还会调用 `rand()`，不宜直接作为 KASLR 的可靠来源。

### BSP 0.4.2 复查与离线实验

- 只读核对 XFS 实机的 SD 卡。按锁文件中两个镜像的实际字节数读取，分别为 LBA 64 起 620 个扇区、LBA 16384 起 3251 个扇区。两者 SHA-256 均匹配 armbian.json。此次启动在 0 秒记录缺少种子，16.33 秒才记录 CRNG 初始化完成。用户空间服务、安装随机数工具或更新 initramfs 都赶不上此次内核的 KASLR 决策。
- 使用项目 DTB（SHA-256 前缀 0367e0929c35）与 libfdt 1.7.2 在主机内存中模拟交接。原始树无 kaslr-seed，单写 rng-seed 无效。写入 8 字节大端测试值后，按 [Linux arm64 早期读取逻辑](https://github.com/torvalds/linux/blob/v6.12/arch/arm64/kernel/pi/kaslr_early.c#L21-L38) 模拟读取、清零和二次读取，结果符合预期。模拟取值失败时删除旧属性，全零值跳过写入，压紧设备树后新增属性返回 FDT_ERR_NOSPACE。上述测试使用主机随机源，未运行真实 U-Boot 或内核。
- 建议在锁定版 [fdt_chosen()](https://github.com/radxa/u-boot/blob/39cd993e5d6296635438e84f4576b3a9bf76f86e/common/fdt_support.c#L350) 获取 chosen 节点后、[收紧 FDT 空间](https://github.com/radxa/u-boot/blob/39cd993e5d6296635438e84f4576b3a9bf76f86e/common/image-fdt.c#L644) 前加入 H68K 专用逻辑。优先验证驱动探测、时钟和硬件读取超时处理，确认后续板级 fixup 保留该属性。错误路径需确保不会把残留种子交给内核。该修改涉及 SD 卡原始引导区，现有 BSP 的 APT 更新不会替换这里的 U-Boot。

### 后续方案与验收

当前构建未启用 `CONFIG_BOARD_RNG_SEED`、`CONFIG_CMD_RNG`、`CONFIG_CMD_UUID`、`CONFIG_CMD_SETEXPR` 或 `CONFIG_EFI_LOADER`。尚未找到仅修改现有启动脚本就能可靠获取硬件随机值的方案。更换主线 U-Boot 或切换 EFI 需要重新验证整条启动链，暂不采用。

若后续推进，优先在备用 SD 卡上分阶段验证以下方案。当前仓库尚未实现自编译引导器或种子注入。

1. 固定当前 Radxa 源码、Armbian 补丁、板级配置、DDR 与 BL31，先复现无功能改动的启动基线。将实验产物与默认镜像隔离，保留已验证的官方引导器作回退。不要改写在用 SD 卡的引导区或 eMMC Android。
2. 在 Linux FDT 交接前验证 `dm_rng_read()`。每次启动独立读取新鲜随机值，仅修改内存中交给 Linux 的 `/chosen/kaslr-seed`，保持磁盘 DTB 和校验清单不变。若另行提供 `rng-seed`，使用独立随机数据。禁止使用固定值、序列号或时间戳代替随机种子，不打印、不持久化种子。
3. 验证读取失败、全零值和 FDT 写入失败路径。记录错误并允许沿原流程启动，不能复用旧值或误报启用。用内核明确的启用状态验证成功，不能只凭告警消失判断。
4. 建议完成 10 次热重启、5 次冷启动，分别验证 ext4 和 XFS、四网口与固定 MAC、DTB 哈希、APT 内核更新及回退，并确认拔卡后原 Android 仍可启动。

### 只读复查

```sh
sudo dmesg | grep -iE 'kaslr|random: crng'
grep CONFIG_RANDOMIZE_BASE /boot/config-$(uname -r)
cat /sys/class/misc/hw_random/rng_current
sudo h68k-check
```

[内核 loglevel 参数](https://docs.kernel.org/admin-guide/kernel-parameters.html)只调整控制台输出阈值。BSP 0.4.1 使用 `loglevel=4`，保留 tty1 和 ttyS2，仍可通过 dmesg 排查早期启动。
