ENTRY(entry)
SECTIONS {
    . = 0x08200000;
    .text : { KEEP(*(.start)) *(.text*) *(.rodata*) }
    .data : { *(.data*) *(.bss*) }
    ASSERT(entry == 0x08200000, "unexpected KASLR entry")
    ASSERT(SIZEOF(.data) == 0, "unexpected writable data")
    ASSERT(. <= 0x08210000, "KASLR helper too large")
}
