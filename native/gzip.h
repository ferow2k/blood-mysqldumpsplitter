#ifndef DUMP_GZIP_H
#define DUMP_GZIP_H

#include <stdio.h>

// One ordered output stream at a time, with a fixed level for the whole run.
// Flush before switching files. Cleanup discards any unpublished blocks.
int gzip_write(FILE *file, int level, const unsigned char *data, size_t n);
int gzip_flush(FILE *file);
void gzip_cleanup(void);

#endif
