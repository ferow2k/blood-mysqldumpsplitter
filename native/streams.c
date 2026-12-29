// POSIX stream adapter. Codecs inherit file descriptors, never shell commands.
#define _GNU_SOURCE
#include "gzip.h"
#include <errno.h>
#include <fcntl.h>

#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>
#include <zlib.h>

extern char **environ;
typedef struct { FILE *file; pid_t pid; } Stream;
static Stream input, output;
static char *temp, *target;
static gzFile gzip_in;
static int gzip_out, gzip_level;

static int finish(Stream *s) {
    int bad = s->file && fclose(s->file);
    s->file = NULL;
    if (s->pid) {
        int status;
        pid_t rc;
        do { rc = waitpid(s->pid, &status, 0); } while (rc < 0 && errno == EINTR);
        s->pid = 0;
        if (rc < 0 || status) bad = 1;
    }
    return bad;
}

static int connect_stream(Stream *s, int fd, char *codec, int writing) {
    if (fd < 0) return 1;
    fcntl(fd, F_SETFD, FD_CLOEXEC);
    if (strcmp(codec, "none")) {
        int p[2];
        if (pipe(p)) { close(fd); return 1; }
        posix_spawn_file_actions_t actions;
        int err = posix_spawn_file_actions_init(&actions);
        if (!err) {
            char *args[] = {codec, writing ? "-c" : "-dc", NULL};
            err = posix_spawn_file_actions_adddup2(&actions, writing ? p[0] : fd, 0)
               || posix_spawn_file_actions_adddup2(&actions, writing ? fd : p[1], 1)
               || posix_spawn_file_actions_addclose(&actions, p[0])
               || posix_spawn_file_actions_addclose(&actions, p[1])
               || posix_spawnp(&s->pid, codec, &actions, NULL, args, environ);
            posix_spawn_file_actions_destroy(&actions);
        }
        close(fd);
        close(p[!writing]);
        fd = p[writing];
        if (err) { s->pid = 0; close(fd); return 1; }
        fcntl(fd, F_SETFD, FD_CLOEXEC);
    }
    s->file = fdopen(fd, writing ? "wb" : "rb");
    if (!s->file) { close(fd); finish(s); return 1; }
    return 0;
}

int dump_open(const char *path, size_t n, const char *codec, size_t len, int writing, int level) {
    if (memchr(path, 0, n) || len > 10) return 1;
    char program[11] = {0};
    memcpy(program, codec, len);
    if (writing) {
        target = strndup(path, n);
        char *path_template;
        if (!target || asprintf(&path_template, "%s.part.XXXXXX", target) < 0) return 1;
        int fd = mkstemp(path_template);
        if (fd < 0) { free(path_template); return 1; }
        temp = path_template;
        gzip_out = !strcmp(program, "gzip");
        gzip_level = level;
        return connect_stream(&output, fd, gzip_out ? "none" : program, 1);
    }
    signal(SIGPIPE, SIG_IGN);
    char *name = strndup(path, n);
    if (!name) return 1;
    int fd = !strcmp(name, "-") ? dup(0) : open(name, O_RDONLY);
    free(name);
    if (fd >= 0 && !strcmp(program, "gzip")) {
        fcntl(fd, F_SETFD, FD_CLOEXEC);
        gzip_in = gzdopen(fd, "rb");
        if (!gzip_in) { close(fd); return 1; }
        gzbuffer(gzip_in, 128 * 1024);
        return gzdirect(gzip_in); // reject zlib's transparent plain-file fallback
    }
    return connect_stream(&input, fd, program, 0);
}

long long dump_read(unsigned char *buf, size_t n) {
    if (gzip_in) return gzread(gzip_in, buf, (unsigned)n);
    ssize_t got;
    do { got = read(fileno(input.file), buf, n); } while (got < 0 && errno == EINTR);
    return got;
}

int dump_write(const unsigned char *buf, size_t n) {
    if (gzip_out) return gzip_write(output.file, gzip_level, buf, n);
    return n && fwrite(buf, 1, n, output.file) != n;
}

int dump_end_input(void) {
    if (!gzip_in) return finish(&input);
    int status = gzclose(gzip_in);
    gzip_in = NULL;
    return status != Z_OK;
}

int dump_publish(void) {
    if (gzip_out && gzip_flush(output.file)) return 1;
    // A hard link publishes the complete file without replacing an existing path.
    if (finish(&output) || link(temp, target)) return 1;
    unlink(temp);
    free(temp); free(target);
    temp = target = NULL;
    return 0;
}

void dump_cleanup(void) {
    gzip_cleanup();
    finish(&output);
    dump_end_input();
    if (temp) unlink(temp);
    free(temp); free(target);
    temp = target = NULL;
}
