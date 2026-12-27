KERNEL_SRC ?= work/linux-source-6.12
KERNEL_ARCHIVE ?= /usr/src/linux-source-6.12.tar.xz
export KERNEL_SRC

.PHONY: help source lint dtb verify check
help:
	@echo "make source   Extract Debian 6.12 device tree sources"
	@echo "make dtb      Build and validate the H68K DTB"
	@echo "make verify   Check the existing DTB"
	@echo "make check    Run ShellCheck and build the DTB"
	@echo "make uboot    Fetch and validate the pinned Armbian boot files"
	@echo "make verify-uboot  Recheck boot files and SD layout offline"
	@echo "make bsp      Build the arm64 board support package"
	@echo "make verify-bsp  Test the built package in temporary directories"
	@echo "make rootfs   Build Debian 13 Minimal on arm64 Linux as root"
	@echo "make verify-rootfs  Inspect the compressed root filesystem"
	@echo "make image    Assemble, check and compress the SD card image"
	@echo "make verify-image  Verify the published image checksum and XZ stream"

source:
	mkdir -p work
	tar -xf "$(KERNEL_ARCHIVE)" -C work \
		linux-source-6.12/arch/arm64/boot/dts/rockchip \
		linux-source-6.12/include/dt-bindings \
		linux-source-6.12/include/uapi/linux/input-event-codes.h

lint:
	shellcheck -x scripts/*.sh tests/ssh-login.sh packages/h68k-bsp/hook rootfs/overlay/usr/local/sbin/h68k-first-login
	@for file in scripts/*.sh; do bash -n "$$file" || exit 1; done

dtb:
	bash scripts/build-dtb.sh

verify:
	bash scripts/verify-dtb.sh

check: lint dtb

.PHONY: uboot verify-uboot
export UBOOT_DEB
uboot:
	python3 scripts/uboot.py $(if $(UBOOT_DEB),--deb "$$UBOOT_DEB")

verify-uboot:
	python3 scripts/uboot.py --verify
	python3 -B -m unittest discover -s tests -p "test_uboot.py"

.PHONY: bsp verify-bsp
bsp: dtb
	bash scripts/build-bsp.sh

verify-bsp:
	python3 -B -m unittest discover -s tests -p "test_bsp.py"
	python3 -B -m unittest discover -s tests -p "test_network.py"

.PHONY: rootfs verify-rootfs
rootfs:
	bash scripts/build-rootfs.sh

verify-rootfs: test-minimal
	cd output && shasum -a 256 -c debian-13-h68k-arm64-rootfs.sha256
	python3 -B scripts/verify-rootfs.py

.PHONY: image verify-image test-growth
.PHONY: test-minimal
test-minimal:
	python3 -B -m unittest discover -s tests -p "test_minimal.py"

test-growth:
	python3 -B -m unittest discover -s tests -p "test_growth.py"

image: verify-uboot verify-rootfs test-growth
	python3 -B scripts/build-image.py

verify-image:
	set -e; cd output; for fs in ext4 xfs; do \
		img=debian-13-h68k-arm64-$$fs.img; \
		shasum -a 256 -c "$$img.xz.sha256"; xz -t "$$img.xz"; test -s "$$img.json"; \
	done
