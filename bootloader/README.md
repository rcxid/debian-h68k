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

### BSP 0.5.0 实现

本项目锁定的 Armbian U-Boot 支持 `go`、`fdt` 和 `crc32`。正式方案不需要重编引导器。Debian 内核及磁盘上的板级 DTB 均不打补丁。构建机用 Clang 和 LLD 编译 [AArch64 辅助程序](../packages/h68k-bsp/kaslr.c)，目标系统无需编译器。构建镜像时核对 FIT 锁定值，在实机生成脚本时只读核对 SD 卡 LBA 16384 起的 3251 个扇区。未知 FIT 使用原始启动路径。

1. [BSP 同步程序](../packages/h68k-bsp/update_boot.py) 校验辅助程序 SHA-256，写入按内容命名的文件并回读，在最后发布 boot.scr。识别原 loglevel=7 和 4 的托管脚本。默认、加载失败后的备用项和手动回退均使用各自的 DTB，分别请求新种子。
2. U-Boot 将辅助程序装到 0x08200000，限制读取长度，按本版 filesize 的 `0x` 格式核对长度。校验用暂存地址为 0x08210000 和 0x08210008。CRC32 检测意外损坏，不能抵御可同时篡改 FAT 脚本和二进制的攻击者。此方案不提供安全启动。
3. U-Boot 的 libfdt 在 0x08300000 原地扩展 DTB 到 128 KiB 并写入 8 字节全零占位。辅助程序检查 FDT 头、结构块、属性名和长度，只接受根节点下 chosen 的空 kaslr-seed 属性。没有固定的属性偏移。成功时设置 fdt_high 为全一，避免额外复制带种子的设备树。
4. 辅助程序暂时打开 [RK3568 的两个非安全 TRNG 时钟](https://github.com/torvalds/linux/blob/v6.12/drivers/clk/rockchip/clk-rk3568.c)，按 [Linux Rockchip RNG 驱动](https://github.com/torvalds/linux/blob/v6.12/drivers/char/hw_random/rockchip-rng.c) 的寄存器定义读取两次。轮询有上限，拒绝零、全一和相同值，恢复采样与门控设置。仅把第二次的 64 位值按大端写入 RAM，不打印、不写文件、不用序列号或时间戳替代。此检查不能证明随机源的熵质量。
5. 跳过标记、辅助程序加载或 CRC 失败、属性准备失败、硬件返回错误时继续 booti，由 Linux 判断能否启用 KASLR。手动绕过见 [BSP 恢复说明](../packages/h68k-bsp/README.md#kaslr-与启动救援)。

### 验证范围

- H68K 实机，XFS 根分区，Debian 6.12.122+deb13-arm64。原地安装 0.4.3 → 0.5.0 后三次热重启，三个不同的 boot ID 都打印 `KASLR enabled`，SSH 正常回连。第一次后执行 `update-initramfs -u`，钩子切换启动槽位，原始 DTB 散列不变，后两次从新槽启动。未采集种子或内核地址。
- 自动测试覆盖设备树布局变化、异常输入、辅助文件损坏、旧版脚本迁移、ext4/XFS、两代内核增删和回退。脚本分支用模拟命令验证，不等同于在板上运行 U-Boot。实机仅有一个内核，尚未验证跨 ABI 的 APT 升级和真实双内核回退。冷启动、其他硬件版本和 ext4 实机仍待验证。

### 早期实验

0.4.3 上用 boot.scr.uimg、临时 DTB 和固定属性偏移的程序完成过一次概念验证。前两次误判 filesize 格式导致未执行辅助程序，改为带 0x 前缀后成功。所有临时文件均已清理。正式实现只使用托管 boot.scr，不保留优先级更高的实验脚本。

### 修复前的实机与源码证据

- **Linux 启动阶段**。H68K 上的 Debian `6.12.122+deb13-arm64` 启用了 `CONFIG_RANDOMIZE_BASE=y`。命令行未指定 `nokaslr`，启动日志明确报告 `KASLR disabled due to lack of seed`。本机 CPU 特性未列出 RNDR。Linux 后续可用 `rockchip-rng`，但此时已经错过内核地址随机化的时机。
- **内核读取规则**。Debian 6.12 源码 `arch/arm64/kernel/pi/kaslr_early.c` 中，`get_kaslr_seed()` 读取并清零设备树 `/chosen/kaslr-seed`。需要 8 字节非零值，取不到有效值时 `kaslr_early_init()` 尝试 CPU RNDR。仅检查启动后的设备树无法推断引导器交接时的属性值。
- **引导器硬件支持**。当前 U-Boot 配置已启用 `CONFIG_DM_RNG`、`CONFIG_RNG_ROCKCHIP` 和 `CONFIG_ROCKCHIP_CRYPTO_V2`。实包 FIT 内的控制设备树中，`rng@fe388000` 状态为 `okay`，兼容串为 `rockchip,cryptov2-rng`，可对应到 [Rockchip RNG 驱动](https://github.com/radxa/u-boot/blob/39cd993e5d6296635438e84f4576b3a9bf76f86e/drivers/rng/rockchip_rng.c#L191)。上面的实验验证了直接读取路径，驱动接口仍待验证。
- **交接路径**。`boot.scr` 调用 `booti` 后，[Linux 启动准备](https://github.com/radxa/u-boot/blob/39cd993e5d6296635438e84f4576b3a9bf76f86e/arch/arm/lib/bootm.c#L233) 进入 [FDT 处理流程](https://github.com/radxa/u-boot/blob/39cd993e5d6296635438e84f4576b3a9bf76f86e/common/image-fdt.c#L615)。锁定版本的 [fdt_chosen()](https://github.com/radxa/u-boot/blob/39cd993e5d6296635438e84f4576b3a9bf76f86e/common/fdt_support.c#L355) 在启用 `CONFIG_BOARD_RNG_SEED` 时写入的是 `rng-seed`，单独打开该选项不能满足上述 `kaslr-seed` 读取规则。[board_rng_seed()](https://github.com/radxa/u-boot/blob/39cd993e5d6296635438e84f4576b3a9bf76f86e/arch/arm/mach-rockchip/board.c#L1246) 在硬件读取失败后还会调用 `rand()`，不宜直接作为 KASLR 的可靠来源。

### BSP 0.4.2 复查与离线实验

- 只读核对 XFS 实机的 SD 卡。按锁文件中两个镜像的实际字节数读取，分别为 LBA 64 起 620 个扇区、LBA 16384 起 3251 个扇区。两者 SHA-256 均匹配 armbian.json。此次启动在 0 秒记录缺少种子，16.33 秒才记录 CRNG 初始化完成。用户空间服务、安装随机数工具或更新 initramfs 都赶不上此次内核的 KASLR 决策。
- 使用项目 DTB（SHA-256 前缀 0367e0929c35）与 libfdt 1.7.2 在主机内存中模拟交接。原始树无 kaslr-seed，单写 rng-seed 无效。写入 8 字节大端测试值后，按 [Linux arm64 早期读取逻辑](https://github.com/torvalds/linux/blob/v6.12/arch/arm64/kernel/pi/kaslr_early.c#L21-L38) 模拟读取、清零和二次读取，结果符合预期。模拟取值失败时删除旧属性，全零值跳过写入，压紧设备树后新增属性返回 FDT_ERR_NOSPACE。上述测试使用主机随机源，未运行真实 U-Boot 或内核。
- 若改为自编译 U-Boot，可在锁定版 [fdt_chosen()](https://github.com/radxa/u-boot/blob/39cd993e5d6296635438e84f4576b3a9bf76f86e/common/fdt_support.c#L350) 获取 chosen 节点后、[收紧 FDT 空间](https://github.com/radxa/u-boot/blob/39cd993e5d6296635438e84f4576b3a9bf76f86e/common/image-fdt.c#L644) 前加入 H68K 专用逻辑。优先验证驱动探测、时钟和硬件读取超时处理，确认后续板级 fixup 保留该属性。错误路径需确保不会把残留种子交给内核。该修改涉及 SD 卡原始引导区，现有 BSP 的 APT 更新不会替换这里的 U-Boot。

### 只读复查

```sh
sudo dmesg | grep -iE 'kaslr|random: crng'
grep CONFIG_RANDOMIZE_BASE /boot/config-$(uname -r)
cat /sys/class/misc/hw_random/rng_current
sudo h68k-check
```

[内核 loglevel 参数](https://docs.kernel.org/admin-guide/kernel-parameters.html)只调整控制台输出阈值。BSP 0.4.1 使用 `loglevel=4`，保留 tty1 和 ttyS2，仍可通过 dmesg 排查早期启动。
