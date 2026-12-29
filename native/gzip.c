#include "gzip.h"

#if defined(__APPLE__) && __has_include("/opt/homebrew/include/libdeflate.h")
#include "/opt/homebrew/include/libdeflate.h"
#else
#include <libdeflate.h>
#endif
#ifdef __APPLE__
#include <dispatch/dispatch.h>
#else
#include <pthread.h>
#endif

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// Independent gzip members can be encoded concurrently. Only the main thread
// writes the file, draining this bounded ring in submission order.
enum { BLOCK = 512 * 1024, JOBS = 8 };
typedef struct {
    struct libdeflate_compressor *encoder;
    unsigned char *src, *dst;
    size_t used, capacity, size;
#ifdef __APPLE__
    dispatch_group_t group;
#else
    pthread_t thread;
    int started;
#endif
} Job;
static Job jobs[JOBS];
static unsigned head, pending;

static void encode(void *arg) {
    Job *j = arg;
    j->size = libdeflate_gzip_compress(j->encoder, j->src, j->used, j->dst, j->capacity);
}

#ifndef __APPLE__
static void *encode_thread(void *arg) {
    encode(arg);
    return NULL;
}
#endif

static int drain_one(FILE *file) {
    Job *j = &jobs[head];
#ifdef __APPLE__
    if (j->group) dispatch_group_wait(j->group, DISPATCH_TIME_FOREVER);
#else
    if (j->started) pthread_join(j->thread, NULL);
    j->started = 0;
#endif
    int bad = file && (!j->size || fwrite(j->dst, 1, j->size, file) != j->size);
    j->used = 0;
    head = (head + 1) % JOBS;
    pending--;
    return bad;
}

static Job *tail(void) { return &jobs[(head + pending) % JOBS]; }

int gzip_write(FILE *file, int level, const unsigned char *data, size_t n) {
    while (n) {
        if (pending == JOBS && drain_one(file)) return 1;
        Job *j = tail();
        if (!j->encoder) {
            j->encoder = libdeflate_alloc_compressor(level);
            if (!j->encoder) return 1;
            j->capacity = libdeflate_gzip_compress_bound(j->encoder, BLOCK);
            j->src = malloc(BLOCK);
            j->dst = malloc(j->capacity);
            if (!j->src || !j->dst) return 1;
        }
        size_t take = n < BLOCK - j->used ? n : BLOCK - j->used;
        memcpy(j->src + j->used, data, take);
        j->used += take;
        data += take;
        n -= take;
        if (j->used == BLOCK) {
#ifdef __APPLE__
            // Reuse the system worker pool instead of creating a thread per block.
            if (!j->group) j->group = dispatch_group_create();
            dispatch_group_async_f(j->group, dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), j, encode);
#else
            j->started = pthread_create(&j->thread, NULL, encode_thread, j) == 0;
            if (!j->started) encode(j);
#endif
            pending++;
        }
    }
    return 0;
}

int gzip_flush(FILE *file) {
    if (pending < JOBS && tail()->used) {
        // Small tables and the last partial block run on the calling thread.
        encode(tail());
        pending++;
    }
    while (pending) if (drain_one(file)) return 1;
    head = 0;
    return 0;
}

void gzip_cleanup(void) {
    while (pending) drain_one(NULL);
    head = 0;
    for (unsigned i = 0; i < JOBS; i++) {
        Job *j = &jobs[i];
        if (j->encoder) libdeflate_free_compressor(j->encoder);
#ifdef __APPLE__
        if (j->group) dispatch_release(j->group);
#endif
        free(j->src);
        free(j->dst);
        *j = (Job){0};
    }
}
