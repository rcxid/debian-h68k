# h68k-bsp 0.5.0

适用于本项目的 Debian 13 arm64、6.12 内核和独立 FAT 启动分区。包含板级 DTB、校验清单、同步程序、Hook 和只读诊断命令。安装过程不写 U-Boot、分区表或 eMMC。与 u-boot-menu、flash-kernel 冲突，请勿直接安装到其他板子的系统。

## KASLR 与启动救援

0.5.0 在已验证的 H68K SD 卡上使用 RK3568 硬件随机数。安装包后由现有钩子同步，重启才对当前内核生效。升级前请备份 BOOT 分区。使用项目以外的 U-Boot 时，FIT 校验不匹配会保留旧的无辅助程序启动方式。无需修改 Android 或重新烧写引导器。

- 重启后执行 `sudo h68k-check`。应分别看到 `KASLR helper and boot script` 和 `KASLR enabled`，前者检查磁盘文件，后者来自本次内核日志。刚启动时校时可能未完成。可用 `sudo dmesg | grep -i kaslr` 复查。
- 如果启动异常，断电后用读卡器在 BOOT 根目录创建 `no-kaslr.txt`（可为空），保留 boot.scr。下次启动会跳过辅助程序，内核仍按原顺序选择。删除此文件并重启恢复。此标记与 `rollback.txt` 相互独立。
- 辅助程序按 SHA-256 存在 BOOT 的 h68k 目录，供两代内核共用。损坏时可在系统内运行 `sudo h68k-update-boot` 重新同步。不要复用早期实验的 boot.scr.uimg。0.4.x 无法识别新脚本，降级需同时恢复与内核、槽位匹配的完整备份。
- [实现与测试范围](../../bootloader/README.md#kaslr-调查) 包括已验证和待验证的启动场景。

## 稳定网口地址

适用于 ext4 和 XFS 镜像。安装 deb 不重载网络。下一次开机前可执行 `sudo h68k-network-init --preview` 查看将要生成的配置。首次启用可能改变四个有线口的 DHCPv4 租约，建议在路由器中按新 MAC 绑定地址，准备好备用登录方式。DHCP 服务器决定最终 IP。

- systemd-networkd 启动前，h68k-network-init.service 最多等待 PCIe 网口 5 秒，在 /run/systemd/network 创建 19-h68k-*.network。它沿用镜像 DHCPv4 与 IPv6 RA 配置，并给四个有线口设置 ClientIdentifier=mac。无线、千兆 MAC 和 IPv6 DUID 均不修改。
- 仅匹配 10ec:8125、r8169 和指定平台路径。0001:01:00.0 与 0002:01:00.0 分别编号 1、2。保留永久 MAC。没有永久地址时，对 ASCII 字符串 `h68k-rtl8125-v1:<小写16位板级序列号>:<编号>` 取 SHA-256 前六字节，首字节最低两位置为二进制 10。板级序列号来自运行时设备树，若引导器改变它，地址也会变化。重复序列号可能造成地址冲突。
- 仅对项目原始 20-h68k.network 生效。修改该文件或在 /etc/systemd/network 新增 .network、.link、对应配置片段目录或 .netdev 会跳过生成。无有效序列号时沿用原配置，探测失败的端口保留原策略。networkd 仅通过 Wants 拉起服务，失败不阻塞网络启动。
- 退出方法为 `sudo touch /etc/h68k/disable-network-init` 后重启。移除此标记后重启即可恢复。临时文件随重启清空。不要在当前 SSH 链路上手动重载网络。
- 启动后查看 `sudo h68k-info`、`sudo h68k-check` 和 `sudo journalctl -b -u h68k-network-init`。检查 MAC、重复地址和已有 DHCPv4 租约的客户端标识。端口未接线时无法核实租约。实际验证时记录两个地址，分别重启及重刷后对照。

已在 XFS 实机验证两个 RTL8125B 自动应用派生 MAC，升级 0.4.1 并重启后地址不变。enP2p1s0 已确认 DHCPv4 客户端标识使用 MAC。另一口租约与跨重刷稳定性待测。

## APT 定时任务

0.4.3 保留四个网口的 `RequiredForOnline=no`。默认网络配置下，APT 的等待程序无法选出必需接口，即使已经联网，定时任务也可能反复等待 30 秒。

BSP 仅为 `apt-daily.service` 和 `apt-daily-upgrade.service` 替换 Debian 13 的 ExecStartPre。新命令根据板载设备路径找出实际接口名，显式等待任一有线口达到 networkd 的 routable 状态，最多 30 秒。该状态不保证 DNS 或外网连通。沿用原服务的容错行为，超时后继续执行。手动 apt、全局网络等待和网口配置不变。

检测到自定义网络配置、禁用网络初始化、未找到板载网口或缺少 networkd 等待程序时，调用原有 apt-helper。若另有自定义 ExecStartPre，请用 `systemctl cat apt-daily.service apt-daily-upgrade.service` 核对顺序，10-h68k-wait.conf 会清空在它之前定义的预执行命令。

安装后可执行 `time sudo /usr/sbin/h68k-network-init --apt-wait` 单独测试。该模式不写配置。实机临时解包验证时仅 end1 联网，两次耗时均约 0.22 秒。用 `journalctl -b -u apt-daily -u apt-daily-upgrade` 复查后续定时任务。

## 已知启动日志

- 两个 GMAC 报 tx_delay、rx_delay 缺失时，先检查 rgmii-id 模式、协商和错误计数。当前 end1 千兆全双工，收发错误为零，保留已验证的设备树。
- r8169 初始随机 MAC 由 BSP 后续处理。以 h68k-check 的最终 MAC 和 DHCP 检查为准。
- PCIe 根端口 0002:00:00.0 的 BAR 分配提示与网卡端点不同。当前 0002:01:00.0 资源已分配，两路链路均为 5 GT/s ×1。若端点消失或链路降速再排查。
- USB 键盘接收器一次描述符错误 -32 后重试成功。若反复断连或枚举失败，应另行排查 USB 供电、Hub 和设备。
- mmc0 启动时的 HS200 时钟提示后已识别 eMMC，CRC 和超时计数为零。SD 根分区使用 mmc1，需分别检查。
- 出现 KASLR 缺少种子时，检查跳过标记、辅助文件及 SD 引导器版本，参见上方救援说明。

## 只读诊断

从 0.3.1 起提供两个命令，无需额外安装诊断软件。请在内核升级、initramfs 更新和首次扩容结束后运行，避免读到正在切换的文件。

```sh
sudo h68k-info
sudo h68k-check
echo $?
```

- `h68k-info` 显示板型、SoC、Debian 与已安装 BSP 版本、运行内核、温度、分区剩余空间和网口状态。普通用户可运行 `/usr/sbin/h68k-info` 查看基础信息。root 还可查看 SD 默认内核、上一版、回退标记、预计下次启动内核和 BSP 设备树校验值。
- `h68k-check` 需要 root。校验板型、挂载类型、UUID、同卡分区、boot.scr、启动优先级、各代启动文件指纹、Image 和关键模块（根文件系统、SD、两类有线网卡）。默认代额外比对 BSP DTB 与 initramfs，回退代按保存的指纹验证。检查升级 Hook、BOOT 空间、扩容标记、网口数量、USB 驱动绑定和失败的 systemd 单元。不会重写文件、重启服务或重新探测 USB。
- 退出码 0 表示检查通过，1 表示有警告，2 表示关键检查失败或无法完成。未插网线不触发警告。空间估算按最大一代文件加 1 MiB 计算。出现服务告警时，用 `sudo journalctl -b -u 服务名` 查看原因。

0.4.1 增加以下检查，均为只读。

| 检查 | 解释 |
|---|---|
| SD | 从根分区 sysfs 路径定位 MMC 主机，汇总 debugfs err_stats 中的 CRC 与超时计数。计数非零或不可读时告警，不自动挂载 debugfs。中断延迟提示与 CRC 错误分开看。 |
| PCIe | 查看两个 RTL8125B 端点当前链路。低于 5 GT/s ×1 或读不到时告警。以太网协商速率另见网络列表。 |
| XFS / ext4 | 筛查当前 dmesg 中匹配根分区或同盘的文件系统异常和 I/O 错误，命中时返回失败。日志有容量限制，不能替代离线检查。 |
| KASLR | 依据当前内核日志明确的启用或禁用消息判断。禁用或缺少明确记录时告警。 |
| NTP | 读取 timedatectl 的 NTPSynchronized。刚联网可能尚未校时，稍后复查。 |

升级自动识别完整匹配的旧版 `loglevel=7` 脚本，重新生成 `loglevel=4`，两个内核启动路径使用同一参数。未托管或损坏的脚本仍拒绝覆盖。0.4.0 不认识新版脚本，降级前需恢复匹配的旧版脚本和对应启动文件。

校验针对磁盘上的启动文件。不能据此判断运行时 DTB 的全部属性、外设吞吐或下次冷启动结果。

### GPU 与可选 Mesa

从 0.4.2 起，两个命令按板载 GPU 的 sysfs 路径查找驱动和对应的 DRM 渲染节点。Mali-G52 型号依据 RK3568 设备树识别。频率来自 devfreq，当前值随负载变化，max OPP 表示可用频点中的最高值。频率不可读时显示 unknown。

`h68k-check` 在 Panfrost 未绑定或对应渲染字符设备缺失时返回 WARN。Mesa 行只报告 Debian 的 mesa-libgallium 包状态，未安装是正常的 Minimal 配置。诊断不会创建图形上下文，也不检查当前用户是否有权访问渲染节点。

需要离屏 3D 渲染时可按需安装以下运行库，无需桌面。

```sh
sudo apt install --no-install-recommends libgl1-mesa-dri libegl-mesa0 libegl1 libgles2 libgbm1
```

普通用户直接访问渲染节点需要相应权限。可用 `ls -l /dev/dri/renderD*` 和 `id` 核对。BSP 不修改用户组。

实机已用 Mesa 25.0.7 和 Panfrost 完成 OpenGL ES 3.1 离屏三角形绘制及像素回读。另在运行 BSP 0.4.1 的 XFS 系统上临时解包验证 0.4.2 的两个诊断工具，识别到 renderD128 和 200–800 MHz 可用频点。尚未验证 niri 桌面输出。

## sd-7-1 原地升级

适用于已用本项目临时 boot.scr 进入 Debian 的 SD 卡。先备份 BOOT，确认 / 和 /boot/firmware 分别挂载在同一 SD 卡的第 2 和第 1 分区。不要格式化或写入 eMMC。将同一 [Release](https://github.com/rcxid/debian-h68k/releases) 中的 deb 和对应 .sha256 复制到板子上的同一目录，在该目录执行以下命令，每一步成功后再继续。

```sh
lsblk -f
sha256sum -c h68k-bsp_0.5.0_arm64.deb.sha256
sudo apt install ./h68k-bsp_0.5.0_arm64.deb
sudo h68k-update-boot
sudo ls -l /boot/firmware/{boot.scr,sd71.scr}
sudo reboot
```

仅识别 sd-7-1 原始根 UUID 和已知临时脚本散列。安装时保留根目录的 Image、uInitrd、board.dtb、extlinux.bak，临时脚本另存为 sd71.scr。若正式脚本无法启动，关机后用读卡器备份新 boot.scr，把 sd71.scr 复制为 boot.scr，并保持 extlinux.bak 原名。此救援方式需要原内核模块仍在。未知 boot.scr、优先级更高的 boot.scr.uimg 或非项目 extlinux.conf 会阻止同步。旧版托管的 extlinux.conf 在新脚本就绪后改名为 extlinux.old。

## 内核回退

同步输出两个 ABI 后，默认先尝试较新的版本。加载失败或 booti 返回时尝试下一项。内核接管后死机不会自动重启回退。要优先启动旧版，在 BOOT 根目录创建非空 rollback.txt（用读卡器也可以），例如执行 `echo 1 | sudo tee /boot/firmware/rollback.txt`，然后重启，使用 `uname -r` 确认。删除该文件并重启恢复默认顺序。标记持续生效，指向当前第二个 ABI，继续升级前请确认版本。仅一个 ABI 时标记无效。

## 镜像集成

1. 在项目根目录运行 `make bsp` 和 `make verify-bsp`。目标系统中安装 linux-image-arm64、initramfs-tools 和构建出的本地 deb。先不要创建 /etc/h68k/boot.conf，这样构建根文件系统时各个 Hook 不会碰宿主的启动目录。
2. 将目标 ext4 或 XFS 根分区和 FAT32 启动分区分别挂到目标系统的 / 和 /boot/firmware，按 UUID 写好 fstab。确保目标环境的 findmnt 能读出两个实际挂载点的 UUID，准备好内核、modules.dep 和 initramfs。
3. 镜像组装器在目标系统创建 /etc/h68k/boot.conf，第一行写根文件系统 UUID，第二行写大写的 FAT UUID。均为裸值，不加 UUID= 前缀。以下仅示意格式。

```text
11111111-2222-3333-4444-555555555555
1234-ABCD
```

4. 在目标系统以 root 运行 `h68k-update-boot` 完成首次同步。核对 /boot/firmware/boot.scr 和各代文件，确认 root=UUID、Image、uInitrd、board.dtb 均指向本卡。配置缺失时自动 Hook 会跳过，手动命令会报错。配置错误、挂载缺失或只读时停止。镜像复制后若重新生成 UUID，需要一起更新 fstab、boot.conf 并重新生成启动脚本（需先备份并移走旧 boot.scr）。

## 更新行为

BSP 0.3.0 起通过 findmnt 读取实际根文件系统类型，仅接受 ext4 和 XFS，并在 boot.scr 中写入对应 rootfstype。两行 boot.conf 格式保持不变。安装 BSP 不会转换已有根分区的格式。

- Debian 的 /etc/kernel/postinst.d、/etc/kernel/postrm.d、/etc/initramfs/post-update.d 和 BSP 的 postinst 共用同一程序和 /run 下的锁。安装或重建 initramfs 时校验传入的 ABI。首版拒绝未适配的系列和非原始 ARM64 Image。报错会让相应的软件包配置失败，修复原因后再执行 `dpkg --configure -a`。
- 按 dpkg 版本顺序选择最多两个已安装的 6.12 arm64 内核。每个启动项都显式加载自己目录下的 H68K DTB。新内核只使用 /usr/lib/h68k-bsp/dtb/current 下校验通过的 DTB，不读取 Debian 内核的同名 DTB。升级 BSP 时保留上一内核启动项原先的 DTB。
- 按内核版本和三个文件的内容散列生成目录名。文件先写入临时目录，刷盘并回读校验，再发布启动脚本。重复触发且内容不变时不重写启动脚本。拒绝覆盖其他工具生成的启动脚本。空间不足、复制失败或输入缺失时，旧启动脚本保留。中断后可能留下临时目录，清理前应核对启动脚本引用。
- /etc/apt/apt.conf.d/99h68k-kernels 用 APT::NeverAutoRemove 保护两套 linux-image 包，避免后续自动清理模块。它不能阻止手动删除。删除内核后按剩余 ABI 重建启动脚本。仅有一个 ABI 时没有第二个回退项。首次更新后先验证新内核，再考虑删除旧包。
- 降级或停用 BSP 前需先安排替代启动机制。移除包不会撤销已写入的 FAT 引导文件，也不会自动清除 boot.conf 和 APT 保留规则。

## 验证边界

[测试](../../tests/test_bsp.py) 解包真实 deb，在临时目录模拟目标文件系统、挂载查询和内核版本，覆盖多次同步、内核增删、DTB 更新、仅刷新 initramfs、错误 UUID、空间不足和复制失败。CI 另在一次性 Debian 容器安装 deb 并检查 Hook。模拟不能证明 FAT 断电恢复、initramfs 内容完整、APT 真实升级或回退脚本可启动。SD 卡验收仍需执行主文档第 5 节。
