"""Drive the shared ring wakeup with deterministic QNX wait and post outcomes."""
from pathlib import Path
import subprocess
import tempfile

include = Path(__file__).resolve().parents[1] / "src/dsp/include"
code = r"""
#include <assert.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <time.h>
#define __QNXNTO__
#include "cpl_ring_event.h"

static struct cpl_ring_event event;
static volatile uint32_t wpos;
static int inits, posts, waits, error, notify;
int sem_init(sem_t *s, int shared, unsigned n)
{
    assert(s == &event.sem && shared == 1 && n == 0);
    ++inits;
    return error;
}
int sem_post(sem_t *s)
{
    assert(s == &event.sem && !event.armed);
    ++posts;
    return error;
}
int TimerTimeout_r(int clock, int mask, void *ev, const uint64_t *ns, void *old)
{
    assert(clock == CLOCK_MONOTONIC && mask == _NTO_TIMEOUT_SEM && !ev && !old);
    assert(*ns && *ns < 100000000 && event.armed);
    return 0;
}
int SyncSemWait_r(sem_t *s, int flags)
{
    assert(s == &event.sem && !flags && event.armed);
    ++waits;
    if (notify) {
        ++wpos;
        cpl_event_signal(&event);
        cpl_event_signal(&event);
    }
    return error;
}
int main(void)
{
    assert(!cpl_event_wait(&event, &wpos, 0));  /* legacy writer */
    cpl_event_init(&event);
    cpl_event_init(&event);                    /* reconnect */
    assert(inits == 1 && event.state == CPL_EVENT_READY);
    cpl_event_signal(&event);                  /* no waiting reader */
    assert(!posts);
    wpos = 1;
    assert(cpl_event_wait(&event, &wpos, 0) && !event.armed && !waits);
    notify = 1;
    assert(cpl_event_wait(&event, &wpos, 1) && !event.armed && posts == 1);
    notify = 0;
    error = -ETIMEDOUT;
    assert(cpl_event_wait(&event, &wpos, 2) && !event.armed);
    error = -EINTR;
    assert(cpl_event_wait(&event, &wpos, 2) && !event.armed);
    error = -EINVAL;
    assert(!cpl_event_wait(&event, &wpos, 2) && event.state == CPL_EVENT_OFF);
    cpl_event_init(&event);
    assert(inits == 1);
    event = (struct cpl_ring_event){0};
    cpl_event_init(&event);
    assert(inits == 2 && !cpl_event_wait(&event, &wpos, 2));
    event.state = CPL_EVENT_READY;
    event.armed = 1;
    cpl_event_signal(&event);
    assert(event.state == CPL_EVENT_OFF && !event.armed);
}
"""
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp)
    (path / "sys").mkdir()
    (path / "semaphore.h").write_text("""
typedef struct { uint32_t words[2]; } sem_t;
int sem_init(sem_t *, int, unsigned);
int sem_post(sem_t *);
""")
    (path / "sys/neutrino.h").write_text("""
#define _NTO_TIMEOUT_SEM 256
int TimerTimeout_r(int, int, void *, const uint64_t *, void *);
int SyncSemWait_r(sem_t *, int);
""")
    exe = path / "event"
    subprocess.run(["cc", "-std=gnu11", "-O2", "-Wall", "-Werror", "-I", tmp, "-I", include,
                    "-x", "c", "-", "-o", exe], input=code, text=True, check=True)
    subprocess.run([exe], check=True)
