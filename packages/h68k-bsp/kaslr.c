// SPDX-License-Identifier: GPL-2.0-only
/* H68K, RK3568. Freestanding AArch64 U-Boot "go" application.
 * Register definitions: Linux 6.12 rockchip-rng.c and clk-rk3568.c.
 * No firmware services, environmental data, logging or persistent seed.
 */
typedef unsigned char u8;
typedef unsigned int u32;
typedef unsigned long long u64;

#define FDT_LIMIT 0x20000u

static u32 be32(const u8 *p)
{
    return (u32)p[0] << 24 | (u32)p[1] << 16 | (u32)p[2] << 8 | p[3];
}

static int equal(const u8 *s, const char *name, u32 remaining)
{
    while (remaining-- && *s == *name) {
        if (!*s)
            return 1;
        s++;
        name++;
    }
    return 0;
}

/* Walk the structure block of a v17 DTB. Accept only the empty 8-byte
 * placeholder that U-Boot created directly under the root's chosen node. */
static u8 *placeholder(u8 *dt, u32 capacity)
{
    if (capacity < 40 || be32(dt) != 0xd00dfeed || be32(dt + 20) != 17)
        return 0;
    u32 size = be32(dt + 4), pos = be32(dt + 8), strings = be32(dt + 12);
    u32 names = be32(dt + 32), length = be32(dt + 36);
    if (size > capacity || size > FDT_LIMIT || pos < 40 || (pos & 3) ||
        strings > size || names > size - strings || pos > strings ||
        length > strings - pos)
        return 0;

    u32 end = pos + length, depth = 0;
    int chosen = 0;
    while (pos + 4 <= end) {
        u32 token = be32(dt + pos);
        pos += 4;
        if (token == 1) { /* FDT_BEGIN_NODE */
            if (++depth == 2)
                chosen = equal(dt + pos, "chosen", end - pos);
            while (pos < end && dt[pos])
                pos++;
            pos = (pos + 4) & ~3u;
        } else if (token == 2) { /* FDT_END_NODE */
            if (!depth || !--depth)
                return 0;
        } else if (token == 3) { /* FDT_PROP */
            if (pos + 8 > end)
                return 0;
            u32 len = be32(dt + pos), name = be32(dt + pos + 4);
            pos += 8;
            if (len > end - pos || name >= names)
                return 0;
            if (chosen && depth == 2 && len == 8 &&
                equal(dt + strings + name, "kaslr-seed", names - name) &&
                !be32(dt + pos) && !be32(dt + pos + 4))
                return dt + pos;
            pos += (len + 3) & ~3u;
        } else if (token != 4) { /* FDT_NOP */
            return 0;
        }
    }
    return 0;
}

static int inject(u8 *dst, u64 first, u64 second)
{
    if (!first || !second || first == second || first == ~0ULL || second == ~0ULL)
        return 1;
    for (unsigned i = 0; i < 8; i++)
        dst[i] = second >> (56 - 8 * i);
    return 0;
}

#ifndef HOST_TEST
#define REG(a) (*(volatile u32 *)(a))
#define GATE   REG(0xfdd20324UL) /* CRU_CLKGATE_CON09 */
#define CTL    REG(0xfe388400UL)
#define SAMPLE REG(0xfe388404UL)
#define LO     REG(0xfe388410UL)
#define HI     REG(0xfe388414UL)
#define BARRIER() __asm__ volatile("dsb sy" ::: "memory")

static u64 read_sample(void)
{
    CTL = 0x10001; /* write-enable and start */
    BARRIER();
    for (unsigned i = 0; i < 1000000; i++) {
        if (!(CTL & 1)) {
            BARRIER();
            u32 a = LO, b = HI;
            return ((u64)a << 32) | b;
        }
    }
    return 0;
}

__attribute__((section(".start"))) unsigned long entry(void)
{
    u8 *dst = placeholder((u8 *)0x08300000UL, FDT_LIMIT);
    if (!dst)
        return 2;

    /* Ungate only the two non-secure TRNG clocks, restore before return. */
    u32 mask = 0xc00, old = GATE & mask;
    if (old)
        GATE = old << 16;
    BARRIER();
    int ret = 3;
    if (!(GATE & mask) && !(CTL & 1)) {
        u32 ctl = CTL & 0xffff, period = SAMPLE;
        SAMPLE = 1000;
        CTL = 0xffff0032; /* 256 bits, ring speed 0, enable */
        BARRIER();
        u64 a = read_sample();
        u64 b = a ? read_sample() : 0;
        CTL = 0xffff0000 | ctl;
        SAMPLE = period;
        BARRIER();
        ret = inject(dst, a, b);
    }
    BARRIER();
    if (old)
        GATE = (old << 16) | old;
    BARRIER();
    return ret;
}
#endif
