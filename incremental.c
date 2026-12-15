/* 65tass, phase 8. Distributed under GPL v2 or later.
   One invocation is one build unit. The ordinary -M rule remains usable
   by Make. The additional comments are data, never evaluated as Make code. */
#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#include "incremental.h"
#include "arguments.h"
#include "error.h"
#include "unicode.h"

#ifdef __linux__
#include <errno.h>
#include <locale.h>
#include <langinfo.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define HEADER "# 65tass incremental v1\n"
#define SEAL "# complete "

/* The filenames are owned by file.c until compile_destroy. Also remember
   failed lookups before a successful -I match: a new local file can hide it. */
struct input_s {
    const char *name;
    uint64_t stamp;
    bool absent;
};

static struct input_s *inputs;
static size_t count, capacity;
static char *automatic;
static bool active;
static uint64_t command;

/* FNV-1a is a change detector, not an authentication mechanism. */
static uint64_t mix(uint64_t hash, const void *data, size_t length) {
    const unsigned char *p = (const unsigned char *)data;
    while (length-- != 0) hash = (hash ^ *p++) * UINT64_C(1099511628211);
    return hash;
}

static uint64_t string_key(uint64_t hash, const char *s) {
    return mix(hash, s, strlen(s) + 1);
}

static uint64_t stamp(const struct stat *st) {
    const uint64_t fields[] = {
        st->st_dev, st->st_ino, st->st_size, st->st_mtim.tv_sec, st->st_mtim.tv_nsec,
        st->st_ctim.tv_sec, st->st_ctim.tv_nsec
    };
    return mix(UINT64_C(14695981039346656037), fields, sizeof fields);
}

static bool missing(int err) {
    return err == ENOENT || err == ENOTDIR;
}

static bool path_stamp(const char *name, bool absent, uint64_t *value) {
    struct stat st;
    *value = 0;
    if (stat(name, &st) != 0) return absent && missing(errno);
    if (absent || !S_ISREG(st.st_mode) || access(name, R_OK) != 0) return false;
    *value = stamp(&st);
    return true;
}

/* Enumerate the same targets as makefile(). A missing optional output
   (listing, diagnostics, map, etc.) invalidates the whole invocation. */
static bool target(const char *name, bool append, uint64_t *key) {
    uint64_t value;
    if (name == NULL) return true;
    if (append || dash_name(name) || strcmp(name, arguments.make.name) == 0) return false;
    if (key == NULL) return true;
    if (!path_stamp(name, false, &value)) return false;
    *key = mix(string_key(*key, name), &value, sizeof value);
    return true;
}

static bool targets(uint64_t *key) {
    size_t i;
    for (i = 0; i < arguments.output_len; i++) {
        const struct output_s *o = &arguments.output[i];
        if (!target(o->name, o->append, key) || !target(o->mapname, o->mapappend, key)) return false;
    }
    for (i = 0; i < arguments.symbol_output_len; i++) {
        const struct symbol_output_s *s = &arguments.symbol_output[i];
        if (!target(s->name, s->append, key)) return false;
    }
    return target(arguments.list.name, arguments.list.append, key)
        && target(arguments.error.name, arguments.error.append, key)
        && target(arguments.error.json, arguments.error.json_append, key)
        && target(arguments.source_map.name, false, key)
        && target(arguments.source_map.vice, false, key)
        && target(arguments.opt_report, false, key);
}

static uint64_t input_key(uint64_t key, const char *name, bool absent, uint64_t value) {
    key = string_key(key, absent ? "-" : "+");
    return mix(string_key(key, name), &value, sizeof value);
}

/* Check the exact Make text as well as the unescaped dependency records.
   A partial write, an old plain -M file or any parse error is a miss. */
static bool current(FILE *f) {
    char line[8192], expected[64];
    bool have_input = false;
    uint64_t key = command;
    if (!targets(&key)) return false;
    while (fgets(line, sizeof line, f) != NULL) {
        size_t len = strlen(line);
        if (len == 0 || line[len-1] != '\n') return false;
        if (strncmp(line, SEAL, sizeof SEAL - 1) == 0) {
            snprintf(expected, sizeof expected, SEAL "%016" PRIx64 "\n", key);
            return have_input && strcmp(line, expected) == 0 && getc(f) == EOF && !ferror(f);
        }
        if (strncmp(line, "# + ", 4) == 0 || strncmp(line, "# - ", 4) == 0) {
            uint64_t value;
            bool absent = line[2] == '-';
            line[len-1] = 0;
            if (!path_stamp(line + 4, absent, &value)) return false;
            key = input_key(key, line + 4, absent, value);
            if (!absent) have_input = true;
        } else key = mix(key, line, len);
    }
    return false;
}

bool incremental_begin(int argc, char **argv, int opts) {
    const char *name = arguments.make.name;
    struct stat st;
    uint64_t exe;
    char cwd[4096], header[sizeof HEADER + 1];
    const char *tz = getenv("TZ");
    int i;
    if (!arguments.incremental || arguments.make.append || arguments.output_len == 0) return false;
    for (i = opts; i < argc; i++) if (dash_name(argv[i])) return false;
    if (name == NULL) {
        const char *out = arguments.output[0].name;
        size_t len;
        if (out == NULL || dash_name(out)) return false;
        len = strlen(out);
        if (inc_overflow(&len, 3)) err_msg_out_of_memory();
        new_array(&automatic, len);
        snprintf(automatic, len, "%s.d", out);
        name = arguments.make.name = automatic;
        arguments.make.name_pos = arguments.output[0].name_pos;
    }
    if (dash_name(name) || !targets(NULL) || !getcwd(cwd, sizeof cwd)
        || !path_stamp("/proc/self/exe", false, &exe)) goto fallback;
    /* stat() below uses the internal UTF-8 filenames directly. */
    if (strcmp(nl_langinfo(CODESET), "UTF-8") != 0 && MB_CUR_MAX != 1) goto fallback;
    command = string_key(exe, cwd);
    command = string_key(command, setlocale(LC_CTYPE, NULL));
    command = string_key(command, tz != NULL ? tz : "");
    command = mix(command, &opts, sizeof opts);
    for (i = 0; i < argc; i++) command = string_key(command, argv[i]);
    if (lstat(name, &st) == 0) {
        FILE *f;
        bool owned, hit;
        if (!S_ISREG(st.st_mode)) goto fallback;
        f = fopen_utf8(name, "rb");
        if (f == NULL) goto fallback;
        owned = fgets(header, sizeof header, f) != NULL && strcmp(header, HEADER) == 0;
        hit = owned && current(f);
        fclose(f);
        if (hit) {
            if (arguments.quiet) {
                fputs("Up to date:        ", stdout);
                argv_print(arguments.output[0].name, stdout);
                putchar('\n');
            }
            return true;
        }
        /* Never truncate an unrelated file at the inferred .d path. */
        if (!owned && automatic != NULL) {
            if (arguments.quiet) {
                fputs("Full assembly: preserving existing ", stdout);
                argv_print(name, stdout);
                fputs(" (use -M to select a dependency file)\n", stdout);
            }
            goto fallback;
        }
    } else if (errno != ENOENT) goto fallback;
    active = true;
    return false;
fallback:
    if (automatic != NULL) arguments.make.name = NULL;
    return false;
}

void incremental_input(const char *name, FILE *f, int err) {
    struct stat st;
    struct input_s *input;
    if (!active) return;
    if (strpbrk(name, "\r\n") != NULL || name[0] == 0 || name[strlen(name)-1] == '\\'
        || (f == NULL ? !missing(err) : (fstat(fileno(f), &st) != 0 || !S_ISREG(st.st_mode)))) {
        active = false;
        return;
    }
    if (count == capacity) extend_array(&inputs, &capacity, 32);
    input = &inputs[count++];
    input->name = name;
    input->absent = f == NULL;
    input->stamp = f == NULL ? 0 : stamp(&st);
}

void incremental_header(FILE *f) {
    if (active || (automatic != NULL && arguments.make.name == automatic)) fputs(HEADER, f);
}

/* The seal is the last line and is only written after all outputs and
   diagnostics have closed successfully. A failed build cannot seal a rule. */
bool incremental_commit(void) {
    uint64_t key = command;
    FILE *f;
    size_t i, n;
    char buf[8192];
    bool ok = true;
    if (!active || count == 0 || !targets(&key)) return true;
    f = fopen_utf8(arguments.make.name, "r+");
    if (f == NULL) return false;
    if (fgets(buf, sizeof buf, f) == NULL || strcmp(buf, HEADER) != 0) ok = false;
    while (ok && (n = fread(buf, 1, sizeof buf, f)) != 0) key = mix(key, buf, n);
    if (ferror(f) || fseek(f, 0, SEEK_END) != 0) ok = false;
    for (i = 0; ok && i < count; i++) {
        const struct input_s *input = &inputs[i];
        uint64_t value;
        if (!path_stamp(input->name, input->absent, &value) || input->stamp != value) {
            /* The file changed during assembly. Leave the Make rule unsealed. */
            return fclose(f) == 0;
        }
        key = input_key(key, input->name, input->absent, value);
        if (fprintf(f, "# %c %s\n", input->absent ? '-' : '+', input->name) < 0) ok = false;
    }
    if (ok && fprintf(f, SEAL "%016" PRIx64 "\n", key) < 0) ok = false;
    return fclose(f) == 0 && ok;
}

void incremental_destroy(void) {
    free(inputs);
    free(automatic);
    inputs = NULL;
    automatic = NULL;
    count = capacity = 0;
    active = false;
}
#else
/* No reliable Linux file stamps or executable identity. Always assemble. */
bool incremental_begin(int argc, char **argv, int opts) {
    (void)argc; (void)argv; (void)opts;
    return false;
}
void incremental_input(const char *name, FILE *f, int err) { (void)name; (void)f; (void)err; }
void incremental_header(FILE *f) { (void)f; }
bool incremental_commit(void) { return true; }
void incremental_destroy(void) {}
#endif
