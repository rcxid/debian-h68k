# h68k-bsp 0.1.0

适用于本项目的 Debian 13 arm64、6.12 内核和独立 FAT 启动分区。包里只有板级 DTB、校验清单、同步程序和 Hook。安装过程不写 U-Boot、分区表或 eMMC。与 u-boot-menu、flash-kernel 冲突，请勿直接安装到其他板子的系统。

## 镜像集成

1. 在项目根目录运行 `make bsp` 和 `make verify-bsp`。目标系统中安装 linux-image-arm64、initramfs-tools 和构建出的本地 deb。先不要创建 /etc/h68k/boot.conf，这样构建根文件系统时各个 Hook 不会碰宿主的启动目录。
2. 将目标 ext4 根分区和 FAT32 启动分区分别挂到目标系统的 / 和 /boot/firmware，按 UUID 写好 fstab。确保目标环境的 findmnt 能读出两个实际挂载点的 UUID，准备好内核、modules.dep 和 initramfs。
3. 镜像组装器在目标系统创建 /etc/h68k/boot.conf，第一行写目标 ext4 UUID，第二行写大写的 FAT UUID。均为裸值，不加 UUID= 前缀。以下仅示意格式。

```text
11111111-2222-3333-4444-555555555555
1234-ABCD
```

4. 在目标系统以 root 运行 `h68k-update-boot` 完成首次同步。核对 /boot/firmware/extlinux/extlinux.conf 和各代文件，确认 root=UUID、Image、initrd、FDT 均指向本卡。配置缺失时自动 Hook 会跳过，手动命令会报错。配置错误、挂载缺失或只读时停止。镜像复制后若重新生成 UUID，需要一起更新 fstab、boot.conf 和菜单。

## 更新行为

- Debian 的 /etc/kernel/postinst.d、/etc/kernel/postrm.d、/etc/initramfs/post-update.d 和 BSP 的 postinst 共用同一程序和 /run 下的锁。安装或重建 initramfs 时校验传入的 ABI。首版拒绝未适配的系列和非原始 ARM64 Image。报错会让相应的软件包配置失败，修复原因后再执行 `dpkg --configure -a`。
- 按 dpkg 版本顺序选择最多两个已安装的 6.12 arm64 内核。每个菜单项都显式加载自己目录下的 H68K DTB。新内核只使用 /usr/lib/h68k-bsp/dtb/current 下校验通过的 DTB，不读取 Debian 内核的同名 DTB。升级 BSP 时保留上一内核菜单项原先的 DTB。
- 按内核版本和三个文件的内容散列生成目录名。文件先写入临时目录，刷盘并回读校验，再发布菜单。重复触发且内容不变时不重写菜单。拒绝覆盖其他工具生成的菜单。空间不足、复制失败或输入缺失时，旧菜单保留。中断后可能留下临时目录，清理前应核对菜单引用。
- /etc/apt/apt.conf.d/99h68k-kernels 用 APT::NeverAutoRemove 保护两套 linux-image 包，避免后续自动清理模块。它不能阻止手动删除。删除内核后按剩余 ABI 重建菜单。仅有一个 ABI 时没有第二个回退项。首次更新后先验证新内核，再考虑删除旧包。
- 降级或停用 BSP 前需先安排替代启动机制。移除包不会撤销已写入的 FAT 引导文件，也不会自动清除 boot.conf 和 APT 保留规则。

## 验证边界

[测试](../../tests/test_bsp.py) 解包真实 deb，在临时目录模拟目标文件系统、挂载查询和内核版本，覆盖多次同步、内核增删、DTB 更新、仅刷新 initramfs、错误 UUID、空间不足和复制失败。CI 另在一次性 Debian 容器安装 deb 并检查 Hook。模拟不能证明 FAT 断电恢复、initramfs 内容完整、APT 真实升级或串口菜单可启动。SD 卡验收仍需执行主文档第 5 节。
