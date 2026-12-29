#ifndef CPL_RING_EVENT_H
#define CPL_RING_EVENT_H

#include <stdint.h>
#ifdef __QNXNTO__
#include <errno.h>
#include <semaphore.h>
#include <sys/neutrino.h>
#include <time.h>
#endif

/* Last 16 reserved bytes of LIV1. One producer, one consumer on the CIC's
 * single SH4. The ring owns the semaphore, not a phone session or a PID. */
struct cpl_ring_event {
    volatile uint32_t state, armed;
#ifdef __QNXNTO__
    sem_t sem;
#else
    uint32_t reserved[2];
#endif
};
typedef char cpl_event_size_check[sizeof(struct cpl_ring_event) == 16 ? 1 : -1];

#define CPL_EVENT_READY 0x43504531u /* CPE1 */
#define CPL_EVENT_OFF   0x43504530u

#ifdef __QNXNTO__
/* Only the writer initializes, before publishing READY. If it dies during
 * initialization the next writer leaves the object alone and polling works. */
static inline void cpl_event_init(struct cpl_ring_event *e)
{
    if (e->state != 0)
        return;
    e->state = CPL_EVENT_OFF;
    e->armed = 0;
    if (sem_init(&e->sem, 1, 0) == 0) {
        __asm__ __volatile__("" ::: "memory");
        e->state = CPL_EVENT_READY;
    }
}

/* A burst needs at most one wakeup. An older reader never arms the event. */
static inline void cpl_event_signal(struct cpl_ring_event *e)
{
    __asm__ __volatile__("" ::: "memory");
    if (e->state == CPL_EVENT_READY && e->armed) {
        e->armed = 0;
        if (sem_post(&e->sem) != 0)
            e->state = CPL_EVENT_OFF;
    }
}

/* Return 0 to use the original short poll. Recheck wpos after arming so
 * even a frame written between the empty check and this call is noticed.
 * Use a relative deadline: setting the car's date must not extend a wait. */
static inline int cpl_event_wait(struct cpl_ring_event *e, const volatile uint32_t *wpos, uint32_t empty_at)
{
    const uint64_t timeout_ns = 15000000;
    int rc;
    if (e->state != CPL_EVENT_READY)
        return 0;
    e->armed = 1;
    __asm__ __volatile__("" ::: "memory");
    if (*wpos != empty_at) {
        e->armed = 0;
        return 1;
    }
    rc = TimerTimeout_r(CLOCK_MONOTONIC, _NTO_TIMEOUT_SEM, NULL, &timeout_ns, NULL);
    if (rc >= 0)
        rc = SyncSemWait_r(&e->sem, 0);
    e->armed = 0;
    if (rc >= 0 || rc == -ETIMEDOUT || rc == -EINTR)
        return 1;
    e->state = CPL_EVENT_OFF;
    return 0;
}
#else
static inline void cpl_event_init(struct cpl_ring_event *e) { (void)e; }
static inline void cpl_event_signal(struct cpl_ring_event *e) { (void)e; }
static inline int cpl_event_wait(struct cpl_ring_event *e, const volatile uint32_t *p, uint32_t w)
{
    (void)e; (void)p; (void)w;
    return 0;
}
#endif
#endif
