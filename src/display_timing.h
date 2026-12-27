/* SPDX-License-Identifier: MIT */
/* Pure logo-duration timing (no hardware access, host testable).
 *
 * The logo is held for a fixed number of VCNT wraps so its on-screen
 * time is explicit: 60 frames on NTSC, 50 on PAL.  A wrap is counted
 * when the observed VCNT is less than the previously observed value.
 */
#ifndef OSS3DO_DISPLAY_TIMING_H
#define OSS3DO_DISPLAY_TIMING_H

#include <stdint.h>

typedef struct {
    uint32_t last_vcnt;
    uint32_t frames;
    uint32_t target_frames;
    int started;
    int expired;
} LogoTiming;

static inline uint32_t logo_timing_target_frames(int is_pal)
{
    return is_pal ? 50u : 60u;
}

static inline void logo_timing_begin(LogoTiming *t, uint32_t vcnt, int is_pal)
{
    t->last_vcnt = vcnt;
    t->frames = 0;
    t->target_frames = logo_timing_target_frames(is_pal);
    t->started = 1;
    t->expired = 0;
}

static inline void logo_timing_mark_expired(LogoTiming *t)
{
    t->expired = 1;
}

/* Count VCNT wraps and report when the logo window has elapsed.  Returns
 * 1 once frames >= target_frames for a started, unexpired timer, else 0.
 * Polling before begin, after expiry, or at the same VCNT is safe and
 * does not advance the frame count. */
static inline int logo_timing_poll(LogoTiming *t, uint32_t vcnt)
{
    if (!t->started || t->expired)
        return 0;
    if (vcnt < t->last_vcnt)
        t->frames++;
    t->last_vcnt = vcnt;
    return t->frames >= t->target_frames;
}

#endif
