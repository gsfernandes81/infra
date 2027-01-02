// Linux rsync fixture: expose an ordinary user xattr as security.selinux.
// Only the test subprocesses load this. No SELinux policy is exercised.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <sys/xattr.h>

static const char label[] = "security.selinux";
static const char backing[] = "user.test_label_";
_Static_assert(sizeof label == sizeof backing, "list size must not change");

static ssize_t translate(char *names, size_t size, ssize_t n)
{
    if (n > 0 && size >= (size_t)n) {
        for (char *p = names; p < names + n; p += strlen(p) + 1) {
            if (!strcmp(p, backing)) {
                memcpy(p, label, sizeof label);
                break;
            }
        }
    }
    return n;
}

#define real(fn) ((__typeof__(&fn))dlsym(RTLD_NEXT, #fn))
#define wrap(prefix, type) \
ssize_t prefix##listxattr(type file, char *names, size_t size) \
{ \
    return translate(names, size, real(prefix##listxattr)(file, names, size)); \
} \
ssize_t prefix##getxattr(type file, const char *name, void *v, size_t size) \
{ \
    return real(prefix##getxattr)(file, strcmp(name, label) ? name : backing, v, size); \
} \
int prefix##setxattr(type file, const char *name, const void *v, size_t size, int flags) \
{ \
    if (!strcmp(name, label)) { \
        const char *deny = getenv("DENY_LABEL_WRITE"); \
        if (deny && strlen(deny) == size && !memcmp(v, deny, size)) { \
            errno = EACCES; \
            return -1; \
        } \
        name = backing; \
    } \
    return real(prefix##setxattr)(file, name, v, size, flags); \
} \
int prefix##removexattr(type file, const char *name) \
{ \
    return real(prefix##removexattr)(file, strcmp(name, label) ? name : backing); \
}

wrap(l, const char *)
wrap(f, int)
