"""Run cicaalive's catch-up code on records from the CarPlay ring writer, including both kinds of wrap."""
from pathlib import Path
import subprocess
import tempfile

src = Path(__file__).resolve().parents[1] / "src"
live = (src / "dsp/cicaalive/live.inc").read_text()
catch_up = live[live.index("#define CU_JUMP_US"):live.index("/* ---------------- reporting undelivered")]
flow = live[live.index("#define VF_N "):live.index("static int vf_page(")]
code = r"""
#include <assert.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>
#include "aa_ring.h"
#include "dsp_ring.h"

static pthread_mutex_t g_clkmu = PTHREAD_MUTEX_INITIALIZER;
static uint32_t page[32];
static struct { uint32_t *page; } g_cb = {page};
static struct { unsigned cu_asks, cu_jumps, cu_drops, cu_age_max, done_dec, done_shown; } g_pace;
static void lg(const char *fmt, ...) { (void)fmt; }
""" + flow + catch_up + r"""
static ring_hdr *r;
static const uint32_t tag = (7u << 16) | 1;
static void start(unsigned offset)
{
    memset(r, 0, sizeof *r);
    r->size = 512;
    r->reader_pid = 1;
    r->wpos = r->rpos = offset;
    g_cb.page[0x2c / 4] = 7;
    memset(&g_pace, 0, sizeof g_pace);
    cu_start(r);
}
static void put(int idr, unsigned at, unsigned pad)
{
    uint8_t data[8] = {0};
    assert(!dsp_vring_put_tag((dsp_vring_hdr *)r, data, sizeof data, idr, at, pad));
}
static int check(unsigned now)
{
    const unsigned char *buf = (const unsigned char *)(r + 1);
    ring_rec h;
    memcpy(&h, buf + r->rpos, sizeof h);
    return cu_check(r, buf, r->rpos, r->wpos, &h, now);
}
int main(void)
{
    /* The reader can outlive a phone session. The last two pictures in the
     * old stream weren't sampled. The first new DSP block already reports 1.
     * With vpics=3 this used to stall the very next picture for 1.5 s. */
    const uint32_t next = (8u << 16) | 1;
    assert(sizeof(ring_hdr) == 592 && sizeof(dsp_vring_hdr) == sizeof(ring_hdr));
    assert(offsetof(dsp_vring_hdr, event) == 576 && offsetof(ring_hdr, event) == 576);
    g_vf.r = g_vf.w = VF_N - 1;
    vf_decoded(VFD_OK, 7, 0, 1);
    vf_sent(1000, 10, 2, tag);
    vf_sent(2000, 20, 3, tag);
    vf_decoded(VFD_NO_BLOCK, 0, 0, 4);
    vf_sent(3000, 30, 5, next | 2);
    vf_sent(4000, 40, 6, next);
    assert(g_vf.w - g_vf.r == 4 && !g_vf.done);
    vf_decoded(VFD_OK, 8, 1, 7);
    assert(g_vf.w - g_vf.r == 1 && g_vf.done == 60 && g_pace.done_dec == 1);
    vf_decoded(VFD_OK, 8, 1, 8);
    assert(g_vf.done == 60);
    vf_decoded(VFD_OK, 8, 2, 9);
    assert(g_vf.r == g_vf.w && g_vf.done == 100 && g_pace.done_dec == 2);

    /* A reader attaching mid-stream has no reliable zero baseline. */
    memset(&g_vf, 0, sizeof g_vf);
    vf_sent(1000, 10, 1, tag);
    vf_decoded(VFD_OK, 7, 1, 2);
    assert(!g_vf.done && vf_shown(45, 3));
    vf_sent(2000, 20, 4, next | 2);
    vf_decoded(VFD_OK, 8, 42, 5);        /* more than sent */
    assert(g_vf.done == 10);
    vf_decoded(VFD_NO_BLOCK, 0, 0, 6);
    vf_decoded(VFD_OK, 8, 1, 7);         /* a gap alone is not a reset */
    assert(g_vf.done == 10);

    r = calloc(1, RING_BYTES);
    assert(r);
    start(0);
    put(0, 1, tag);
    assert(!check(500001) && !r->want_idr);      /* last picture, no queue */
    put(0, 510001, tag);
    assert(!check(510002) && r->want_idr == 2 && !r->rpos);
    r->want_idr = 0;
    assert(!check(600001) && !r->want_idr);      /* cooldown */
    r->want_idr = 1;
    assert(!check(1300000) && r->want_idr == 1 && !r->rpos);
    start(0);
    put(0, 1, tag);
    put(0, 25001, tag);
    assert(!check(149999) && !r->want_idr);
    assert(!check(150001) && r->want_idr == 2 && !r->rpos); /* same scan, older head */
    put(1, 155001, tag);
    assert(check(155002) && r->rpos == 64 && g_pace.cu_drops == 2);

    /* IDR at zero, after exact fit, short tail or explicit REC_WRAP. */
    for (unsigned tail = 0; tail < 32; tail += 4) {
        start(512 - 64 - tail);
        put(0, 1, tag);
        put(0, 20001, (8u << 16) | 1);           /* stale session: not charged to 7 */
        put(1, 40001, tag);
        put(1, 60001, tag);
        assert(!check(59999) && !r->want_idr);
        assert(check(60001) && !r->rpos && !r->want_idr);
        assert(g_pace.cu_jumps == 1 && g_pace.cu_drops == 2 && r->pad[3] == tag);
        assert(!check(900001) && !r->rpos && !r->want_idr); /* preserve first IDR */
    }
    free(r);
}
"""
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "queue"
    subprocess.run(["cc", "-std=gnu11", "-O2", "-Wall", "-Werror", "-pthread",
                    "-I", src / "dsp/include", "-I", src / "cic", src / "cic/dsp_ring.c",
                    "-x", "c", "-", "-o", out], input=code, text=True, check=True)
    subprocess.run([out], check=True)
