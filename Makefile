KERNEL_SRC ?= work/linux-source-6.12
KERNEL_ARCHIVE ?= /usr/src/linux-source-6.12.tar.xz
export KERNEL_SRC

.PHONY: help source lint dtb verify check
help:
	@echo "make source   Extract Debian 6.12 device tree sources"
	@echo "make dtb      Build and validate the H68K DTB"
	@echo "make verify   Check the existing DTB"
	@echo "make check    Run ShellCheck and build the DTB"

source:
	mkdir -p work
	tar -xf "$(KERNEL_ARCHIVE)" -C work \
		linux-source-6.12/arch/arm64/boot/dts/rockchip \
		linux-source-6.12/include/dt-bindings \
		linux-source-6.12/include/uapi/linux/input-event-codes.h

lint:
	shellcheck -x scripts/*.sh
	@for file in scripts/*.sh; do bash -n "$$file" || exit 1; done

dtb:
	bash scripts/build-dtb.sh

verify:
	bash scripts/verify-dtb.sh

check: lint dtb
