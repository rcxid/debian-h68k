#define HOST_TEST
#include "../packages/h68k-bsp/kaslr.c"
#include <assert.h>
#include <stdio.h>
#include <string.h>

int main(void)
{
    static u8 dt[FDT_LIMIT], before[FDT_LIMIT];
    size_t n = fread(dt, 1, sizeof(dt), stdin);
    assert(n && n < FDT_LIMIT);
    u8 *dst = placeholder(dt, n);
    assert(dst && !placeholder(dt, n - 1));
    memcpy(before, dt, n);
    assert(inject(dst, 0, 1) && inject(dst, 1, 0) && inject(dst, 1, 1));
    assert(inject(dst, ~0ULL, 1) && inject(dst, 1, ~0ULL));
    assert(!memcmp(dt, before, n));
    assert(!inject(dst, 1, 0x123456789abcdef0ULL));
    assert(!placeholder(dt, n));
    assert(be32(dst) == 0x12345678 && be32(dst + 4) == 0x9abcdef0);
    memset(dst, 0, 8);
    assert(!memcmp(dt, before, n));
    memset(dst - 4, 0xff, 4);
    assert(!placeholder(dt, n));
    memset(dt + 36, 0xff, 4);
    assert(!placeholder(dt, n));
    return 0;
}
