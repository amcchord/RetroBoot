#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>

static void chomp(char *s) {
    size_t n = strlen(s);
    while (n > 0 && (s[n - 1] == '\r' || s[n - 1] == '\n')) {
        s[--n] = '\0';
    }
}

static int is_dos_binary(const char *cmdline) {
    char path[512];
    size_t i = 0;
    const char *p = cmdline;
    if (*p == '"') {
        p++;
        while (*p && *p != '"' && i + 1 < sizeof(path)) {
            path[i++] = *p++;
        }
    } else {
        while (*p && *p != ' ' && *p != '\t' && i + 1 < sizeof(path)) {
            path[i++] = *p++;
        }
    }
    path[i] = '\0';
    FILE *f = fopen(path, "rb");
    if (!f) {
        return 0;
    }
    unsigned char hdr[64];
    size_t got = fread(hdr, 1, sizeof(hdr), f);
    if (got < 64 || hdr[0] != 'M' || hdr[1] != 'Z') {
        fclose(f);
        return 0;
    }
    DWORD off = (DWORD)hdr[60] | ((DWORD)hdr[61] << 8) | ((DWORD)hdr[62] << 16) | ((DWORD)hdr[63] << 24);
    unsigned char sig[4] = {0, 0, 0, 0};
    if (off >= 64 && off < 1048576 && fseek(f, (long)off, SEEK_SET) == 0) {
        fread(sig, 1, 4, f);
    }
    fclose(f);
    if (sig[0] == 'P' && sig[1] == 'E' && sig[2] == 0 && sig[3] == 0) {
        return 0;
    }
    if (sig[0] == 'N' && sig[1] == 'E') {
        return 0;
    }
    return 1;
}

static void log_both(const char *log_path, const char *text) {
    FILE *lf;
    HANDLE h;
    fputs(text, stdout);
    fflush(stdout);
    if (log_path && log_path[0]) {
        lf = fopen(log_path, "ab");
        if (lf) {
            fputs(text, lf);
            fclose(lf);
        }
    }
    h = CreateFileA("COM1", GENERIC_WRITE, 0, NULL, OPEN_EXISTING, 0, NULL);
    if (h != INVALID_HANDLE_VALUE) {
        DWORD wr = 0;
        WriteFile(h, text, (DWORD)strlen(text), &wr, NULL);
        CloseHandle(h);
    }
}

int main(int argc, char **argv) {
    const char *lst = (argc >= 2) ? argv[1] : "C:\\RBQA\\AUDIT.LST";
    const char *log_path = (argc >= 3) ? argv[2] : "C:\\RBQA\\AUDIT.LOG";
    FILE *fp = fopen(lst, "r");
    if (!fp) {
        fprintf(stderr, "rbaudit: failed to open %s\n", lst);
        return 2;
    }
    if (log_path && log_path[0]) {
        FILE *lf = fopen(log_path, "wb");
        if (lf) fclose(lf);
    }
    char line[1024];
    while (fgets(line, sizeof(line), fp)) {
        chomp(line);
        if (!line[0] || line[0] == '#') {
            continue;
        }
        char *p1 = strchr(line, '|');
        char *p2 = p1 ? strchr(p1 + 1, '|') : NULL;
        char *p3 = p2 ? strchr(p2 + 1, '|') : NULL;
        if (!p1 || !p2 || !p3) {
            fprintf(stderr, "rbaudit: bad line: %s\n", line);
            continue;
        }
        *p1 = '\0';
        *p2 = '\0';
        *p3 = '\0';
        const char *gid = line;
        const char *cmdline = p1 + 1;
        const char *workdir = p2 + 1;
        const char *wait_ms = p3 + 1;

        int dos = is_dos_binary(cmdline);
        char msg[1200];
        snprintf(msg, sizeof(msg), "TRYING %s dos=%d\n", gid, dos);
        log_both(log_path, msg);

        char full_cmd[1536];
        snprintf(
            full_cmd,
            sizeof(full_cmd),
            "C:\\RBQA\\rbqa98.exe launch-test %s \"%s\" \"%s\" %s",
            gid,
            cmdline,
            workdir,
            wait_ms
        );

        SECURITY_ATTRIBUTES sa;
        HANDLE hRead = NULL, hWrite = NULL;
        ZeroMemory(&sa, sizeof(sa));
        sa.nLength = sizeof(sa);
        sa.bInheritHandle = TRUE;
        CreatePipe(&hRead, &hWrite, &sa, 0);
        SetHandleInformation(hRead, HANDLE_FLAG_INHERIT, 0);

        STARTUPINFOA si;
        PROCESS_INFORMATION pi;
        ZeroMemory(&si, sizeof(si));
        ZeroMemory(&pi, sizeof(pi));
        si.cb = sizeof(si);
        si.dwFlags = STARTF_USESHOWWINDOW | STARTF_USESTDHANDLES;
        si.wShowWindow = dos ? SW_SHOWNORMAL : SW_HIDE;
        si.hStdOutput = hWrite;
        si.hStdError = hWrite;
        DWORD flags = dos ? CREATE_NEW_CONSOLE : 0;

        if (!CreateProcessA("C:\\RBQA\\rbqa98.exe", full_cmd, NULL, NULL, TRUE, flags, NULL, NULL, &si, &pi)) {
            CloseHandle(hRead);
            CloseHandle(hWrite);
            snprintf(msg, sizeof(msg), "LAUNCH_FAIL %s err=%lu\n", gid, (unsigned long)GetLastError());
            log_both(log_path, msg);
            continue;
        }
        CloseHandle(hWrite);

        DWORD deadline = GetTickCount() + 60000;
        char buf[512];
        for (;;) {
            DWORD avail = 0;
            while (PeekNamedPipe(hRead, NULL, 0, NULL, &avail, NULL) && avail > 0) {
                DWORD rd = 0;
                DWORD to_read = (avail < sizeof(buf) - 1) ? avail : (DWORD)(sizeof(buf) - 1);
                if (!ReadFile(hRead, buf, to_read, &rd, NULL) || rd == 0) break;
                buf[rd] = '\0';
                log_both(log_path, buf);
            }
            if (WaitForSingleObject(pi.hProcess, 100) == WAIT_OBJECT_0) {
                while (PeekNamedPipe(hRead, NULL, 0, NULL, &avail, NULL) && avail > 0) {
                    DWORD rd = 0;
                    DWORD to_read = (avail < sizeof(buf) - 1) ? avail : (DWORD)(sizeof(buf) - 1);
                    if (!ReadFile(hRead, buf, to_read, &rd, NULL) || rd == 0) break;
                    buf[rd] = '\0';
                    log_both(log_path, buf);
                }
                break;
            }
            if ((LONG)(GetTickCount() - deadline) >= 0) {
                snprintf(msg, sizeof(msg), "WAIT_TIMEOUT %s\n", gid);
                log_both(log_path, msg);
                TerminateProcess(pi.hProcess, 124);
                break;
            }
        }
        CloseHandle(hRead);
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
        if (dos) {
            Sleep(1200);
        }
    }
    log_both(log_path, "RBAUDIT_DONE\n");
    fclose(fp);
    return 0;
}
