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

H68K 实机 Debian 6.12.122+deb13-arm64 启用了 CONFIG_RANDOMIZE_BASE，但启动日志明确报告 `KASLR disabled due to lack of seed`。0.4.1 只做诊断，不修改 U-Boot、DTS、内核随机化或熵源。

- Debian 内核源码 `arch/arm64/kernel/pi/kaslr_early.c` 的早期路径读取 /chosen/kaslr-seed，缺失时尝试 CPU RNDR。不能单凭运行时设备树中看不到属性就判断启动器未传递。Linux 启动后 rockchip-rng 可用，无法补做已经结束的内核地址随机化。
- 当前锁定的 Radxa U-Boot 配置启用 DM_RNG、RNG_ROCKCHIP，未开启 BOARD_RNG_SEED 和 CMD_RNG。[该版本 fdt_chosen](https://github.com/radxa/u-boot/blob/39cd993e5d6296635438e84f4576b3a9bf76f86e/common/fdt_support.c#L355) 中 BOARD_RNG_SEED 对应 rng-seed，不能据此认定开启该选项就会传递 kaslr-seed。
- 后续可在备用 SD 上检查 booti 最终传给内核的 FDT、启动阶段硬件随机源是否可用及失败处理。若评估引导器补丁，应逐次启动获取新鲜随机值，避免写入固定种子、序列号或打印种子。用冷启动和热重启日志复核，不在生产卡上直接替换引导区。

[内核 loglevel 参数](https://docs.kernel.org/admin-guide/kernel-parameters.html)只调整控制台输出阈值。项目从 BSP 0.4.1 开始使用 4，保留 tty1 和 ttyS2，仍可通过 dmesg 排查早期启动。
