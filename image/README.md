# SD 卡镜像和首次扩容

镜像是开发测试版，目标为 Hinlink H68K 的 SD 卡。解压后的整盘镜像大小为 3584 MiB，建议使用 8 GB 或更大的空闲 SD 卡。在确认串口启动日志之前，不要对 eMMC 做任何操作。

## 组装

依次完成主文档中的 U-Boot、Rootfs 和 BSP 构建。用 Debian 13 Linux 临时构建环境运行 `sudo make image`，建议预留至少 10 GiB 可用空间。每次同时输出 ext4 和 XFS 两张独立镜像，分别附带 SHA-256 和 JSON 清单。XFS 组装需要 xfsprogs、支持 XFS 的 Linux 内核以及 loop 挂载权限。组装器仅挂载临时分区文件，不写入物理磁盘。每次组装创建独立的 GPT 标识和文件系统 UUID。

| 区域 | 起始位置 | 用途 |
| --- | --- | --- |
| 预留区 | 0 | 保护 MBR、主 GPT，LBA 64 放 idbloader.img，LBA 16384 放 u-boot.itb |
| 分区 1 | 16 MiB | FAT32，512 MiB，Legacy BIOS bootable，挂到 /boot/firmware |
| 分区 2 | 528 MiB | ext4 或 XFS，初始 3055 MiB，挂到 / |
| 尾部 | 3583 MiB | 留给对齐和备份 GPT |

组装时调用与已安装 BSP 一致的脚本生成器，把 Image、uInitrd 和 H68K DTB 放进 FAT 分区。根分区只保留空的 /boot/firmware 挂载点。压缩前检查两个文件系统、启动区字节、脚本引用和文件系统 UUID，逐字节比对分区内容。解压后再比对整盘 SHA-256。输出包含 .img.xz、对应的 .sha256 和记录构建来源、内核、磁盘标识及启动脚本的 .img.json。

## 首次启动

1. 确认目标卡已备份，校验后写入整卡。初次启动拔掉其他 USB 存储，可先按 [免串口登录说明](../README.md) 配置用户名和公钥。需要排查启动来源时连接串口。U-Boot 与 Linux 的串口速率可能不同，见 [启动链说明](../bootloader/README.md)。
2. systemd 在本地文件系统挂载后运行 h68k-grow-root.service。程序根据实际挂载设备和 sysfs 判断卡类型，要求根为 SD 分区 2，启动分区为同卡分区 1。核对文件系统 UUID、GPT 磁盘和分区 GUID、起始扇区、大小及分区数。eMMC、混用不同设备、额外分区或标识不匹配时拒绝扩容。
3. 检测到至少 1 MiB 可用尾部空间时，用 growpart 扩展第二分区，刷新内核分区表并复核大小。核实挂载类型与镜像标记一致后，ext4 调用 resize2fs，XFS 调用 xfs_growfs -d /。成功后删除 /var/lib/h68k/grow-root.json，后续启动跳过。失败则保留标记以便下次启动重试。首次启动请保持供电稳定。
4. 若已扩展分区但内核未更新大小，先查日志并重启。若分区或 UUID 不匹配，先核对启动来源，不要绕过保护强行修改磁盘。

```sh
journalctl -b -u h68k-grow-root.service
lsblk -o NAME,SIZE,TYPE,FSTYPE,UUID,MOUNTPOINTS
findmnt /
findmnt /boot/firmware
df -h /
test ! -e /var/lib/h68k/grow-root.json
```

预期第二分区占用 FAT 分区之后几乎全部容量，根文件系统随之增大。再次启动后应跳过扩容。CI 在压缩产物封存后把临时原始镜像扩大 512 MiB，使用实际 growpart 检查 GPT 扩展和重复运行，ext4 使用 resize2fs 与 e2fsck，XFS 通过 loop 挂载运行 xfs_growfs，核对可用容量增大并卸载执行 xfs_repair -n。该测试不能验证板上 BootROM、内核在线刷新、串口、四个网口或 APT 升级。
