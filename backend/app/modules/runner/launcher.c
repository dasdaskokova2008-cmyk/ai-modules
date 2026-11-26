/*
 * aim-launcher — tiny process launcher for the judge.
 *
 * Why: on Linux the peak RSS (ru_maxrss) of a process forked from a large parent (the Python server,
 * ~100 MB) inherits the parent's RSS high-water mark through fork+exec. A judge must therefore start
 * programs from a SMALL intermediate process. This launcher sets resource limits, forks + execs the
 * program, waits for it and reports the program's own rusage.
 *
 * usage: aim-launcher CPU_SECONDS AS_BYTES FSIZE_BYTES NPROC REPORT_FD -- program [args...]
 *        (0 = no limit). One line is written to REPORT_FD:
 *        "<exit_code> <signal> <user_ms> <sys_ms> <maxrss_kb>\n"
 */
#define _GNU_SOURCE
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/time.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

static void set_limit(int resource, long long soft, long long hard) {
    struct rlimit rl;
    if (soft <= 0) return;
    rl.rlim_cur = (rlim_t)soft;
    rl.rlim_max = (rlim_t)hard;
    setrlimit(resource, &rl);
}

int main(int argc, char **argv) {
    if (argc < 8 || strcmp(argv[6], "--") != 0) {
        fprintf(stderr, "usage: %s CPU AS FSIZE NPROC REPORT_FD -- program [args]\n", argv[0]);
        return 125;
    }
    long long cpu = atoll(argv[1]);
    long long as = atoll(argv[2]);
    long long fsize = atoll(argv[3]);
    long long nproc = atoll(argv[4]);
    int report_fd = atoi(argv[5]);

    pid_t pid = fork();
    if (pid < 0) {
        perror("fork");
        return 125;
    }
    if (pid == 0) {
        struct rlimit core = {0, 0};
        if (report_fd > 2) close(report_fd);
        set_limit(RLIMIT_CPU, cpu, cpu + 1);
#ifdef __linux__
        set_limit(RLIMIT_AS, as, as);
#else
        (void)as;
#endif
        set_limit(RLIMIT_FSIZE, fsize, fsize);
        setrlimit(RLIMIT_CORE, &core);
#ifdef RLIMIT_NPROC
        set_limit(RLIMIT_NPROC, nproc, nproc);
#else
        (void)nproc;
#endif
        execvp(argv[7], &argv[7]);
        fprintf(stderr, "aim-launcher: cannot execute %s: %s\n", argv[7], strerror(errno));
        _exit(127);
    }

    int status = 0;
    struct rusage ru;
    memset(&ru, 0, sizeof(ru));
    while (wait4(pid, &status, 0, &ru) < 0) {
        if (errno != EINTR) {
            perror("wait4");
            return 125;
        }
    }
    long maxrss = ru.ru_maxrss;
#ifdef __APPLE__
    maxrss /= 1024; /* bytes on macOS, kilobytes on Linux */
#endif
    int code = WIFEXITED(status) ? WEXITSTATUS(status) : -1;
    int sig = WIFSIGNALED(status) ? WTERMSIG(status) : 0;
    long user_ms = (long)ru.ru_utime.tv_sec * 1000L + (long)ru.ru_utime.tv_usec / 1000L;
    long sys_ms = (long)ru.ru_stime.tv_sec * 1000L + (long)ru.ru_stime.tv_usec / 1000L;
    dprintf(report_fd, "%d %d %ld %ld %ld\n", code, sig, user_ms, sys_ms, maxrss);
    close(report_fd);
    return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + sig;
}
