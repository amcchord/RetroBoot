/*
 * RetroBoot Windows 98 SE Guest QA Probe (rbqa98.exe)
 * Temporary build/audit tool run during QA inside the guest (removed before final packaging).
 * Verifies:
 *   - PnP Device Manager node Problem/Status codes via HKLM\Enum + Config Manager
 *   - ACPI Power Status (ACLineStatus, BatteryLifePercent)
 *   - ES1370 Audio devices + 440 Hz PCM playback test
 *   - Network HTTP proxy probe (10.0.2.2:8080) & Z:\ SMB drive accessibility
 *   - Print Monitor & RetroBoot Print to PDF GDI PostScript job -> 10.0.2.2:9100
 *   - 3D capabilities (DirectDraw / Direct3D / OpenGL / Glide 2x+3x)
 */

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <winsock.h>
#include <winspool.h>
#include <mmsystem.h>
#include <objbase.h>
#include <shlobj.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

static void com1_log(const char *line);

static void print_banner(const char *sec) {
    printf("\n=== %s ===\n", sec);
}

static int check_pnp_node(HKEY hRoot, const char *path, int *out_total, int *out_errors) {
    HKEY hk = NULL;
    char sub[512];
    DWORD idx = 0;
    DWORD cb = sizeof(sub);

    if (RegOpenKeyExA(hRoot, path, 0, KEY_READ, &hk) != ERROR_SUCCESS) return 0;

    /* Leaf device node has Driver or HardwareID or ConfigFlags */
    {
        DWORD type = 0, sz = 0;
        char drv[256] = "";
        char desc[256] = "";
        char cls[128] = "";
        DWORD cfg = 0;
        sz = sizeof(drv);
        BOOL has_drv = (RegQueryValueExA(hk, "Driver", NULL, &type, (LPBYTE)drv, &sz) == ERROR_SUCCESS);
        sz = sizeof(desc);
        BOOL has_desc = (RegQueryValueExA(hk, "DeviceDesc", NULL, &type, (LPBYTE)desc, &sz) == ERROR_SUCCESS);
        sz = sizeof(cls);
        RegQueryValueExA(hk, "Class", NULL, &type, (LPBYTE)cls, &sz);
        sz = sizeof(cfg);
        BOOL has_cfg = (RegQueryValueExA(hk, "ConfigFlags", NULL, &type, (LPBYTE)&cfg, &sz) == ERROR_SUCCESS);
        if (has_desc || has_drv || has_cfg) {
            /* Check DYN_DATA\Config Manager\Enum for matching HardwareKey -> Problem */
            HKEY hkDyn = NULL, hkDev = NULL;
            DWORD dynIdx = 0;
            char dynName[64];
            DWORD dynSz;
            DWORD problem = 0;
            BOOL found_active = FALSE;
            if (RegOpenKeyExA(HKEY_DYN_DATA, "Config Manager\\Enum", 0, KEY_READ, &hkDyn) == ERROR_SUCCESS) {
                while (1) {
                    dynSz = sizeof(dynName);
                    if (RegEnumKeyExA(hkDyn, dynIdx++, dynName, &dynSz, NULL, NULL, NULL, NULL) != ERROR_SUCCESS) break;
                    if (RegOpenKeyExA(hkDyn, dynName, 0, KEY_READ, &hkDev) == ERROR_SUCCESS) {
                        char hwkey[512] = "";
                        DWORD hwsz = sizeof(hwkey);
                        if (RegQueryValueExA(hkDev, "HardwareKey", NULL, &type, (LPBYTE)hwkey, &hwsz) == ERROR_SUCCESS) {
                            /* path is "Enum\\..." -> HardwareKey skips "Enum\\" */
                            const char *rel = (strncmp(path, "Enum\\", 5) == 0) ? path + 5 : path;
                            if (lstrcmpiA(hwkey, rel) == 0) {
                                DWORD pbsz = sizeof(problem);
                                RegQueryValueExA(hkDev, "Problem", NULL, &type, (LPBYTE)&problem, &pbsz);
                                found_active = TRUE;
                                RegCloseKey(hkDev);
                                break;
                            }
                        }
                        RegCloseKey(hkDev);
                    }
                }
                RegCloseKey(hkDyn);
            }
            if (found_active || !has_drv) {
                (*out_total)++;
                if (problem != 0 || (!has_drv && found_active)) {
                    (*out_errors)++;
                    printf("PROBLEM[%lu] %s | class=%s | drv=%s | desc=%s\n",
                           (unsigned long)problem, path, cls, drv[0] ? drv : "<NONE>", desc);
                } else if (found_active) {
                    printf("OK       %s | class=%s | drv=%s | desc=%s\n",
                           path, cls, drv, desc);
                }
            }
        }
    }

    while (1) {
        cb = sizeof(sub);
        if (RegEnumKeyExA(hk, idx++, sub, &cb, NULL, NULL, NULL, NULL) != ERROR_SUCCESS) break;
        {
            char next[768];
            wsprintfA(next, "%s\\%s", path, sub);
            check_pnp_node(hRoot, next, out_total, out_errors);
        }
    }
    RegCloseKey(hk);
    return 0;
}

static int cmd_pnp(void) {
    int total = 0, errors = 0;
    HKEY hkDisp = NULL;
    HDC hdc = GetDC(NULL);
    print_banner("DISPLAY_AND_PNP");
    if (hdc) {
        printf("DESKTOP %dx%dx%dbpp\n",
               GetDeviceCaps(hdc, HORZRES),
               GetDeviceCaps(hdc, VERTRES),
               GetDeviceCaps(hdc, BITSPIXEL));
        ReleaseDC(NULL, hdc);
    }
    if (RegOpenKeyExA(HKEY_LOCAL_MACHINE, "System\\CurrentControlSet\\Services\\Class\\Display\\0000", 0, KEY_READ, &hkDisp) == ERROR_SUCCESS) {
        char ddesc[256] = "", dinf[256] = "";
        DWORD t = 0, cb = sizeof(ddesc);
        RegQueryValueExA(hkDisp, "DriverDesc", NULL, &t, (LPBYTE)ddesc, &cb);
        cb = sizeof(dinf);
        RegQueryValueExA(hkDisp, "InfPath", NULL, &t, (LPBYTE)dinf, &cb);
        printf("DISPLAY_0000 desc=\"%s\" inf=\"%s\"\n", ddesc, dinf);
        RegCloseKey(hkDisp);
    }
    check_pnp_node(HKEY_LOCAL_MACHINE, "Enum", &total, &errors);
    printf("SUMMARY total=%d errors=%d\n", total, errors);
    return errors == 0 ? 0 : 2;
}

typedef struct { DWORD cbSize; GUID InterfaceClassGuid; DWORD Flags; ULONG_PTR Reserved; } RB_SP_IF_DATA;
typedef struct { DWORD cbSize; char DevicePath[512]; } RB_SP_IF_DETAIL;
typedef HANDLE (WINAPI *PFN_SetupDiGetClassDevsA)(const GUID*, LPCSTR, HWND, DWORD);
typedef BOOL (WINAPI *PFN_SetupDiEnumDeviceInterfaces)(HANDLE, PVOID, const GUID*, DWORD, RB_SP_IF_DATA*);
typedef BOOL (WINAPI *PFN_SetupDiGetDeviceInterfaceDetailA)(HANDLE, RB_SP_IF_DATA*, RB_SP_IF_DETAIL*, DWORD, DWORD*, PVOID);
typedef BOOL (WINAPI *PFN_SetupDiDestroyDeviceInfoList)(HANDLE);

static int query_acpi_battery(char *out_buf, size_t out_sz) {
    static const GUID kGuidBatt = {0x72631e54, 0x78a4, 0x11d0, {0xbc, 0xf7, 0x00, 0xaa, 0x00, 0xb7, 0xb3, 0x2a}};
    HMODULE hSetup = LoadLibraryA("setupapi.dll");
    PFN_SetupDiGetClassDevsA pGetClassDevs;
    PFN_SetupDiEnumDeviceInterfaces pEnumIf;
    PFN_SetupDiGetDeviceInterfaceDetailA pGetDetail;
    PFN_SetupDiDestroyDeviceInfoList pDestroy;
    HANDLE hDev;
    DWORD i;
    int count = 0;

    out_buf[0] = '\0';
    if (!hSetup) return 0;
    pGetClassDevs = (PFN_SetupDiGetClassDevsA)GetProcAddress(hSetup, "SetupDiGetClassDevsA");
    pEnumIf = (PFN_SetupDiEnumDeviceInterfaces)GetProcAddress(hSetup, "SetupDiEnumDeviceInterfaces");
    pGetDetail = (PFN_SetupDiGetDeviceInterfaceDetailA)GetProcAddress(hSetup, "SetupDiGetDeviceInterfaceDetailA");
    pDestroy = (PFN_SetupDiDestroyDeviceInfoList)GetProcAddress(hSetup, "SetupDiDestroyDeviceInfoList");
    if (!pGetClassDevs || !pEnumIf || !pGetDetail || !pDestroy) {
        FreeLibrary(hSetup);
        return 0;
    }
    hDev = pGetClassDevs(&kGuidBatt, NULL, NULL, 0x12 /* DIGCF_PRESENT | DIGCF_DEVICEINTERFACE */);
    if (hDev == INVALID_HANDLE_VALUE) {
        FreeLibrary(hSetup);
        return 0;
    }
    for (i = 0; i < 8; ++i) {
        RB_SP_IF_DATA ifd;
        RB_SP_IF_DETAIL det;
        DWORD req = 0, tag = 0, wait_ms = 0, ret = 0;
        HANDLE hf;
        struct { DWORD tag; DWORD lvl; LONG rate; } qi;
        struct { DWORD caps; BYTE tech; BYTE res[3]; char chem[4]; DWORD des; DWORD full; DWORD warn; DWORD low; DWORD gran1; DWORD gran2; } bi;
        struct { DWORD tag; DWORD timeout; DWORD state; DWORD low; DWORD high; } bws;
        struct { DWORD state; DWORD cap; DWORD volt; LONG rate; } bs;
        memset(&ifd, 0, sizeof(ifd));
        ifd.cbSize = sizeof(ifd);
        if (!pEnumIf(hDev, NULL, &kGuidBatt, i, &ifd)) break;
        memset(&det, 0, sizeof(det));
        det.cbSize = 5;
        if (!pGetDetail(hDev, &ifd, &det, sizeof(det), &req, NULL)) continue;
        hf = CreateFileA(det.DevicePath, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
        if (hf == INVALID_HANDLE_VALUE) continue;
        if (DeviceIoControl(hf, 0x294040 /* IOCTL_BATTERY_QUERY_TAG */, &wait_ms, sizeof(wait_ms), &tag, sizeof(tag), &ret, NULL) && tag != 0) {
            memset(&qi, 0, sizeof(qi)); qi.tag = tag; qi.lvl = 0;
            memset(&bi, 0, sizeof(bi));
            DeviceIoControl(hf, 0x294044 /* IOCTL_BATTERY_QUERY_INFORMATION */, &qi, sizeof(qi), &bi, sizeof(bi), &ret, NULL);
            memset(&bws, 0, sizeof(bws)); bws.tag = tag;
            memset(&bs, 0, sizeof(bs));
            if (DeviceIoControl(hf, 0x29404c /* IOCTL_BATTERY_QUERY_STATUS */, &bws, sizeof(bws), &bs, sizeof(bs), &ret, NULL)) {
                DWORD pct = (bi.full > 0) ? ((bs.cap * 100UL) / bi.full) : 255;
                _snprintf(out_buf, out_sz,
                          "ACPI_BATT idx=%lu tag=%lu state=0x%lX cap=%lu full=%lu pct=%lu volt=%lu rate=%ld",
                          (unsigned long)i, (unsigned long)tag, (unsigned long)bs.state,
                          (unsigned long)bs.cap, (unsigned long)bi.full, (unsigned long)pct,
                          (unsigned long)bs.volt, (long)bs.rate);
                out_buf[out_sz - 1] = '\0';
                count++;
            }
        }
        CloseHandle(hf);
        if (count > 0) break;
    }
    pDestroy(hDev);
    FreeLibrary(hSetup);
    return count;
}

static int cmd_power(void) {
    SYSTEM_POWER_STATUS sps;
    char msg[160], acpi_msg[256];
    print_banner("POWER_STATUS");
    if (!GetSystemPowerStatus(&sps)) {
        wsprintfA(msg, "GetSystemPowerStatus FAILED err=%lu", (unsigned long)GetLastError());
        com1_log(msg);
        printf("%s\n", msg);
    } else {
        wsprintfA(msg, "ACLineStatus=%u BatteryFlag=%u BatteryLifePercent=%u BatteryLifeTime=%lu",
                  (unsigned)sps.ACLineStatus, (unsigned)sps.BatteryFlag,
                  (unsigned)sps.BatteryLifePercent, (unsigned long)sps.BatteryLifeTime);
        com1_log(msg);
        printf("%s\n", msg);
    }
    if (query_acpi_battery(acpi_msg, sizeof(acpi_msg)) > 0) {
        com1_log(acpi_msg);
        printf("%s\n", acpi_msg);
        return 0;
    }
    return 0;
}

static int cmd_audio(void) {
    UINT n = waveOutGetNumDevs(), i;
    HWAVEOUT hwo = NULL;
    WAVEFORMATEX wfx;
    WAVEHDR wh;
    short buf[11025]; /* 0.5 sec @ 22050 Hz mono */

    print_banner("AUDIO");
    printf("waveOutGetNumDevs=%u\n", n);
    for (i = 0; i < n; ++i) {
        WAVEOUTCAPSA caps;
        if (waveOutGetDevCapsA(i, &caps, sizeof(caps)) == MMSYSERR_NOERROR) {
            printf("  dev[%u]: %s (mid=%u pid=%u)\n", i, caps.szPname, caps.wMid, caps.wPid);
        }
    }
    if (n == 0) return 2;

    ZeroMemory(&wfx, sizeof(wfx));
    wfx.wFormatTag = WAVE_FORMAT_PCM;
    wfx.nChannels = 1;
    wfx.nSamplesPerSec = 22050;
    wfx.wBitsPerSample = 16;
    wfx.nBlockAlign = 2;
    wfx.nAvgBytesPerSec = 44100;

    if (waveOutOpen(&hwo, WAVE_MAPPER, &wfx, 0, 0, CALLBACK_NULL) != MMSYSERR_NOERROR) {
        printf("waveOutOpen FAILED\n");
        return 3;
    }
    for (i = 0; i < 11025; ++i) {
        buf[i] = (short)(14000.0 * sin(2.0 * 3.1415926535 * 440.0 * (double)i / 22050.0));
    }
    ZeroMemory(&wh, sizeof(wh));
    wh.lpData = (LPSTR)buf;
    wh.dwBufferLength = sizeof(buf);
    waveOutPrepareHeader(hwo, &wh, sizeof(wh));
    waveOutWrite(hwo, &wh, sizeof(wh));
    Sleep(650);
    waveOutReset(hwo);
    waveOutUnprepareHeader(hwo, &wh, sizeof(wh));
    waveOutClose(hwo);
    printf("PCM_440HZ_PLAYED=OK\n");
    return 0;
}

static int cmd_net(const char *host, int port, const char *path) {
    WSADATA wsa;
    SOCKET s;
    struct sockaddr_in addr;
    char req[256], resp[1024];
    int n, total = 0;
    DWORD attr;

    print_banner("NETWORK_AND_SHARE");
    attr = GetFileAttributesA("Z:\\");
    if (attr == INVALID_FILE_ATTRIBUTES) {
        system("NET USE Z: \\\\RBSHARE\\RETROBOOT /YES > NUL 2>&1");
        attr = GetFileAttributesA("Z:\\");
    }
    printf("Z_DRIVE_ATTR=0x%08lx (%s)\n", (unsigned long)attr,
           (attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY)) ? "OK" : "MISSING");
    {
        DWORD r_attr = GetFileAttributesA("Z:\\README_Z.TXT");
        printf("Z_README_ATTR=0x%08lx (%s)\n", (unsigned long)r_attr,
               (r_attr != INVALID_FILE_ATTRIBUTES && !(r_attr & FILE_ATTRIBUTE_DIRECTORY)) ? "OK" : "MISSING");
    }

    if (WSAStartup(MAKEWORD(1, 1), &wsa) != 0) {
        printf("WSAStartup FAILED\n");
        return 2;
    }
    s = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    ZeroMemory(&addr, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = inet_addr(host);
    addr.sin_port = htons((unsigned short)port);
    if (connect(s, (struct sockaddr *)&addr, sizeof(addr)) != 0) {
        printf("HTTP_CONNECT_FAILED %s:%d wsa=%d\n", host, port, WSAGetLastError());
        closesocket(s);
        WSACleanup();
        return 3;
    }
    sprintf(req, "GET %s HTTP/1.0\r\nHost: %s:%d\r\n\r\n", path, host, port);
    send(s, req, (int)strlen(req), 0);
    resp[0] = '\0';
    while ((n = recv(s, resp + total, (int)(sizeof(resp) - 1 - total), 0)) > 0) {
        total += n;
        if (total >= (int)sizeof(resp) - 1) break;
    }
    resp[total] = '\0';
    closesocket(s);
    WSACleanup();
    {
        char *eol = strchr(resp, '\r');
        if (eol) *eol = '\0';
        printf("HTTP_STATUS bytes=%d first_line=\"%s\"\n", total, resp);
    }
    return total > 0 ? 0 : 4;
}

static int cmd_print(const char *printer_name) {
    HDC hdc;
    DOCINFOA di;
    int job;
    print_banner("PRINT_PS");
    hdc = CreateDCA(NULL, printer_name, NULL, NULL);
    if (!hdc) {
        printf("CreateDCA(%s) FAILED err=%lu\n", printer_name, (unsigned long)GetLastError());
        return 2;
    }
    ZeroMemory(&di, sizeof(di));
    di.cbSize = sizeof(di);
    di.lpszDocName = "RetroBoot QA Test Page";
    job = StartDocA(hdc, &di);
    if (job <= 0) {
        printf("StartDocA FAILED err=%lu\n", (unsigned long)GetLastError());
        DeleteDC(hdc);
        return 3;
    }
    StartPage(hdc);
    TextOutA(hdc, 100, 100, "RetroBoot Windows 98 SE PostScript QA Page", 42);
    EndPage(hdc);
    EndDoc(hdc);
    DeleteDC(hdc);
    printf("PRINT_JOB_SUBMITTED job=%d printer=\"%s\"\n", job, printer_name);
    return 0;
}

static int cmd_3dfx(void) {
    HMODULE hGl2, hGl3, hOgl, hVgl;
    print_banner("3DFX_STACK");
    hGl2 = LoadLibraryA("glide2x.dll");
    if (hGl2) FreeLibrary(hGl2);
    hGl3 = LoadLibraryA("glide3x.dll");
    if (hGl3) FreeLibrary(hGl3);
    hVgl = LoadLibraryA("3dfxVGL.dll");
    if (hVgl) FreeLibrary(hVgl);
    hOgl = LoadLibraryA("opengl32.dll");
    if (hOgl) FreeLibrary(hOgl);
    printf("glide2x=%p glide3x=%p 3dfxVGL=%p opengl32=%p\n",
           (void *)hGl2, (void *)hGl3, (void *)hVgl, (void *)hOgl);
    return (hGl2 && hGl3 && hVgl) ? 0 : 2;
}

static int cmd_install_printer(void) {
    MONITOR_INFO_2A mi;
    DRIVER_INFO_3A di;
    PRINTER_INFO_2A pi;
    HANDLE hPrn = NULL;
    char sysDir[MAX_PATH], drvPath[MAX_PATH], dataPath[MAX_PATH], cfgPath[MAX_PATH], hlpPath[MAX_PATH];
    char depFiles[512];
    HKEY hk = NULL;
    DWORD disp = 0;

    print_banner("INSTALL_PRINTER");
    GetSystemDirectoryA(sysDir, sizeof(sysDir));
    wsprintfA(drvPath, "%s\\PSCRIPT.DRV", sysDir);
    wsprintfA(dataPath, "%s\\APLWCOB1.SPD", sysDir);
    wsprintfA(cfgPath, "%s\\PSCRIPT.DRV", sysDir);
    wsprintfA(hlpPath, "%s\\PSCRIPT.HLP", sysDir);

    /* Ensure monitor registry key & port metadata exist */
    if (RegCreateKeyExA(HKEY_LOCAL_MACHINE,
            "System\\CurrentControlSet\\Control\\Print\\Monitors\\RetroBoot TCP Port\\Ports\\RBTCP:",
            0, NULL, 0, KEY_ALL_ACCESS, NULL, &hk, &disp) == ERROR_SUCCESS) {
        DWORD portNum = 9100;
        RegSetValueExA(hk, "Host", 0, REG_SZ, (const BYTE *)"10.0.2.2", 9);
        RegSetValueExA(hk, "Port", 0, REG_DWORD, (const BYTE *)&portNum, sizeof(portNum));
        RegCloseKey(hk);
    }

    ZeroMemory(&mi, sizeof(mi));
    mi.pName = "RetroBoot TCP Port";
    mi.pEnvironment = "Windows 4.0";
    mi.pDLLName = "rbmon9x.dll";
    if (!AddMonitorA(NULL, 2, (LPBYTE)&mi)) {
        printf("AddMonitorA err=%lu (ok if already registered)\n", (unsigned long)GetLastError());
    } else {
        printf("AddMonitorA OK\n");
    }

    ZeroMemory(depFiles, sizeof(depFiles));
    {
        const char *deps[] = {
            "PSCRIPT.INI", "FONTS.MFM", "ICONLIB.DLL", "PSMON.DLL",
            "TESTPS.TXT", "APPLE380.SPD", "ALW600P.ICM", "ALW600B.ICM", NULL
        };
        int pos = 0, i;
        for (i = 0; deps[i]; ++i) {
            int len = lstrlenA(deps[i]);
            if (pos + len + 2 < (int)sizeof(depFiles)) {
                lstrcpyA(depFiles + pos, deps[i]);
                pos += len + 1;
            }
        }
    }

    ZeroMemory(&di, sizeof(di));
    di.cVersion = 0;
    di.pName = "Apple Color LaserWriter 12/600";
    di.pEnvironment = "Windows 4.0";
    di.pDriverPath = drvPath;
    di.pDataFile = dataPath;
    di.pConfigFile = cfgPath;
    di.pHelpFile = hlpPath;
    di.pDependentFiles = depFiles;
    di.pMonitorName = NULL;
    di.pDefaultDataType = "RAW";
    if (!AddPrinterDriverA(NULL, 3, (LPBYTE)&di)) {
        printf("AddPrinterDriverA err=%lu (ok if already registered)\n", (unsigned long)GetLastError());
    } else {
        printf("AddPrinterDriverA OK\n");
    }

    ZeroMemory(&pi, sizeof(pi));
    pi.pPrinterName = "RetroBoot Print to PDF";
    pi.pPortName = "RBTCP:";
    pi.pDriverName = "Apple Color LaserWriter 12/600";
    pi.pPrintProcessor = "WinPrint";
    pi.pDatatype = "RAW";
    pi.Attributes = PRINTER_ATTRIBUTE_LOCAL;
    hPrn = AddPrinterA(NULL, 2, (LPBYTE)&pi);
    if (!hPrn) {
        printf("AddPrinterA err=%lu (ok if already exists)\n", (unsigned long)GetLastError());
    } else {
        ClosePrinter(hPrn);
        printf("AddPrinterA OK\n");
    }

    WriteProfileStringA("windows", "device", "RetroBoot Print to PDF,PSCRIPT,RBTCP:");
    SendMessageTimeoutA(HWND_BROADCAST, WM_WININICHANGE, 0, (LPARAM)"windows", SMTO_ABORTIFHUNG, 1000, NULL);
    return 0;
}

static int cmd_set_display(DWORD w, DWORD h, DWORD bpp) {
    DEVMODEA dm;
    LONG r;
    print_banner("SET_DISPLAY");
    ZeroMemory(&dm, sizeof(dm));
    dm.dmSize = sizeof(dm);
    dm.dmFields = DM_PELSWIDTH | DM_PELSHEIGHT | DM_BITSPERPEL;
    dm.dmPelsWidth = w;
    dm.dmPelsHeight = h;
    dm.dmBitsPerPel = bpp;
    r = ChangeDisplaySettingsA(&dm, CDS_UPDATEREGISTRY | CDS_GLOBAL);
    printf("ChangeDisplaySettings(%lux%lux%lu) => %ld\n",
           (unsigned long)w, (unsigned long)h, (unsigned long)bpp, (long)r);
    return (r == DISP_CHANGE_SUCCESSFUL || r == DISP_CHANGE_RESTART) ? 0 : 2;
}

static void com1_log(const char *line) {
    char skip[8];
    HANDLE h;
    skip[0] = '\0';
    if (GetEnvironmentVariableA("RBQA_NO_COM1", skip, sizeof(skip)) > 0 && skip[0] == '1') {
        return;
    }
    h = CreateFileA("COM1", GENERIC_WRITE, 0, NULL, OPEN_EXISTING, 0, NULL);
    if (h != INVALID_HANDLE_VALUE) {
        DWORD wr = 0;
        WriteFile(h, line, (DWORD)lstrlenA(line), &wr, NULL);
        WriteFile(h, "\n", 1, &wr, NULL);
        CloseHandle(h);
    }
}

static int cmd_shortcut(const char *lnk_path, const char *target, const char *workdir, const char *args, const char *icon_path, int icon_index) {
    HRESULT hr;
    IShellLinkA *psl = NULL;
    IPersistFile *ppf = NULL;
    WCHAR wsz[MAX_PATH];

    CoInitialize(NULL);
    hr = CoCreateInstance(&CLSID_ShellLink, NULL, CLSCTX_INPROC_SERVER, &IID_IShellLinkA, (void **)&psl);
    if (SUCCEEDED(hr) && psl) {
        psl->lpVtbl->SetPath(psl, target);
        if (workdir && workdir[0]) psl->lpVtbl->SetWorkingDirectory(psl, workdir);
        if (args && args[0]) psl->lpVtbl->SetArguments(psl, args);
        if (icon_path && icon_path[0]) psl->lpVtbl->SetIconLocation(psl, icon_path, icon_index);
        hr = psl->lpVtbl->QueryInterface(psl, &IID_IPersistFile, (void **)&ppf);
        if (SUCCEEDED(hr) && ppf) {
            MultiByteToWideChar(CP_ACP, 0, lnk_path, -1, wsz, MAX_PATH);
            hr = ppf->lpVtbl->Save(ppf, wsz, TRUE);
            ppf->lpVtbl->Release(ppf);
        }
        psl->lpVtbl->Release(psl);
    }
    CoUninitialize();
    printf("SHORTCUT %s -> %s (icon=%s,%d) hr=0x%08lx\n",
           lnk_path, target, (icon_path && icon_path[0]) ? icon_path : "-", icon_index, (unsigned long)hr);
    return SUCCEEDED(hr) ? 0 : 2;
}

struct close_ctx {
    DWORD pid;
    int closed;
    HWND skip[64];
    int nskip;
};

static BOOL is_skipped_hwnd(const struct close_ctx *c, HWND hwnd) {
    int i;
    for (i = 0; i < c->nskip; i++) {
        if (c->skip[i] == hwnd) return TRUE;
    }
    return FALSE;
}

static BOOL CALLBACK enum_snapshot_tty_cb(HWND hwnd, LPARAM lParam) {
    struct close_ctx *c = (struct close_ctx *)lParam;
    char cls[64];
    cls[0] = '\0';
    GetClassNameA(hwnd, cls, sizeof(cls));
    if (lstrcmpiA(cls, "tty") == 0 && c->nskip < 64) {
        c->skip[c->nskip++] = hwnd;
    }
    return TRUE;
}

static BOOL CALLBACK enum_close_cb(HWND hwnd, LPARAM lParam) {
    struct close_ctx *c = (struct close_ctx *)lParam;
    DWORD wpid = 0;
    if (is_skipped_hwnd(c, hwnd)) return TRUE;
    GetWindowThreadProcessId(hwnd, &wpid);
    if (wpid == c->pid) {
        PostMessageA(hwnd, WM_CLOSE, 0, 0);
        c->closed++;
    }
    return TRUE;
}

static BOOL CALLBACK enum_tty_close_cb(HWND hwnd, LPARAM lParam) {
    struct close_ctx *c = (struct close_ctx *)lParam;
    char cls[64];
    if (!IsWindowVisible(hwnd) || is_skipped_hwnd(c, hwnd)) return TRUE;
    cls[0] = '\0';
    GetClassNameA(hwnd, cls, sizeof(cls));
    if (lstrcmpiA(cls, "tty") == 0) {
        PostMessageA(hwnd, WM_SYSCOMMAND, SC_CLOSE, 0);
        PostMessageA(hwnd, WM_CLOSE, 0, 0);
        c->closed++;
    }
    return TRUE;
}

static int is_dos_binary_cmd(const char *cmdline) {
    char path[512];
    size_t i = 0;
    const char *p = cmdline;
    FILE *f;
    unsigned char hdr[64];
    unsigned char sig[4] = {0, 0, 0, 0};
    size_t got;
    DWORD off;
    if (*p == '"') {
        p++;
        while (*p && *p != '"' && i + 1 < sizeof(path)) path[i++] = *p++;
    } else {
        while (*p && *p != ' ' && *p != '\t' && i + 1 < sizeof(path)) path[i++] = *p++;
    }
    path[i] = '\0';
    f = fopen(path, "rb");
    if (!f) return 0;
    got = fread(hdr, 1, sizeof(hdr), f);
    if (got < 64 || hdr[0] != 'M' || hdr[1] != 'Z') { fclose(f); return 0; }
    off = (DWORD)hdr[60] | ((DWORD)hdr[61] << 8) | ((DWORD)hdr[62] << 16) | ((DWORD)hdr[63] << 24);
    if (off >= 64 && off < 1048576 && fseek(f, (long)off, SEEK_SET) == 0) {
        fread(sig, 1, 4, f);
    }
    fclose(f);
    if (sig[0] == 'P' && sig[1] == 'E' && sig[2] == 0 && sig[3] == 0) return 0;
    if (sig[0] == 'N' && sig[1] == 'E') return 0;
    return 1;
}

struct yes_btn_ctx {
    HWND dlg;
    int hits;
};

static BOOL CALLBACK enum_yes_btn_cb(HWND hwnd, LPARAM lParam) {
    struct yes_btn_ctx *yb = (struct yes_btn_ctx *)lParam;
    char cls[32], txt[64];
    cls[0] = '\0'; txt[0] = '\0';
    GetClassNameA(hwnd, cls, sizeof(cls));
    if (lstrcmpiA(cls, "Button") == 0) {
        GetWindowTextA(hwnd, txt, sizeof(txt));
        if (strstr(txt, "Yes") || strstr(txt, "YES") || strstr(txt, "&Yes") || lstrcmpiA(txt, "OK") == 0) {
            int cid = GetDlgCtrlID(hwnd);
            PostMessageA(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, MAKELPARAM(4, 4));
            PostMessageA(hwnd, WM_LBUTTONUP, 0, MAKELPARAM(4, 4));
            PostMessageA(hwnd, BM_CLICK, 0, 0);
            if (yb->dlg && cid) {
                PostMessageA(yb->dlg, WM_COMMAND, MAKEWPARAM((WORD)cid, BN_CLICKED), (LPARAM)hwnd);
            }
            yb->hits++;
            return FALSE;
        }
    }
    return TRUE;
}

static BOOL CALLBACK enum_dos_warn_dlg_cb(HWND hwnd, LPARAM lParam) {
    char cls[32];
    if (!IsWindowVisible(hwnd)) return TRUE;
    cls[0] = '\0';
    GetClassNameA(hwnd, cls, sizeof(cls));
    if (lstrcmpiA(cls, "#32770") == 0) {
        struct yes_btn_ctx yb;
        yb.dlg = hwnd;
        yb.hits = 0;
        EnumChildWindows(hwnd, enum_yes_btn_cb, (LPARAM)&yb);
        if (yb.hits) {
            SetForegroundWindow(hwnd);
            keybd_event(VK_MENU, 0, 0, 0);
            keybd_event('Y', 0, 0, 0);
            Sleep(30);
            keybd_event('Y', 0, KEYEVENTF_KEYUP, 0);
            keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0);
            (*(int *)lParam)++;
        }
    }
    return TRUE;
}

static void click_dos_yes_dialog(void) {
    int clicked = 0;
    EnumWindows(enum_dos_warn_dlg_cb, (LPARAM)&clicked);
}

static void tap_key(BYTE vk) {
    keybd_event(vk, 0, 0, 0);
    Sleep(40);
    keybd_event(vk, 0, KEYEVENTF_KEYUP, 0);
}

static int cmd_launch_test(const char *id, const char *cmd_line, const char *workdir, DWORD wait_ms) {
    STARTUPINFOA si;
    PROCESS_INFORMATION pi;
    struct close_ctx pre_ctx;
    char cmd_buf[1024];
    char msg[512];
    DWORD rc = 0;
    BOOL alive_after_wait = FALSE;
    BOOL clean_exit = FALSE;
    int is_dos = is_dos_binary_cmd(cmd_line);

    ZeroMemory(&pre_ctx, sizeof(pre_ctx));
    EnumWindows(enum_snapshot_tty_cb, (LPARAM)&pre_ctx);

    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    ZeroMemory(&pi, sizeof(pi));
    lstrcpynA(cmd_buf, cmd_line, sizeof(cmd_buf));

    if (!CreateProcessA(NULL, cmd_buf, NULL, NULL, FALSE, is_dos ? CREATE_NEW_CONSOLE : 0, NULL,
                        (workdir && workdir[0]) ? workdir : NULL, &si, &pi)) {
        wsprintfA(msg, "FAIL %s CreateProcess err=%lu", id, (unsigned long)GetLastError());
        com1_log(msg);
        printf("%s\n", msg);
        return 2;
    }

    wsprintfA(msg, "LAUNCHED %s pid=%lu", id, (unsigned long)pi.dwProcessId);
    com1_log(msg);
    printf("%s\n", msg);
    fflush(stdout);

    if (WaitForSingleObject(pi.hProcess, wait_ms) == WAIT_TIMEOUT) {
        struct close_ctx ctx;
        alive_after_wait = TRUE;
        ctx = pre_ctx;
        ctx.pid = pi.dwProcessId;
        ctx.closed = 0;
        if (is_dos) {
            tap_key(VK_F10); Sleep(250);
            tap_key('Y'); Sleep(250);
            if (WaitForSingleObject(pi.hProcess, 1200) == WAIT_OBJECT_0) {
                GetExitCodeProcess(pi.hProcess, &rc);
                clean_exit = TRUE;
            } else {
                tap_key('Q'); Sleep(200);
                tap_key('Y'); Sleep(200);
                keybd_event(VK_CONTROL, 0, 0, 0); tap_key('Q'); keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0); Sleep(200);
                tap_key('Y'); Sleep(200);
                keybd_event(VK_MENU, 0, 0, 0); tap_key('X'); keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0); Sleep(200);
                tap_key('Y'); Sleep(200);
                if (WaitForSingleObject(pi.hProcess, 1500) == WAIT_OBJECT_0) {
                    GetExitCodeProcess(pi.hProcess, &rc);
                    clean_exit = TRUE;
                } else {
                    int k;
                    EnumWindows(enum_tty_close_cb, (LPARAM)&ctx);
                    for (k = 0; k < 25; k++) {
                        Sleep(300);
                        EnumWindows(enum_tty_close_cb, (LPARAM)&ctx);
                        click_dos_yes_dialog();
                        if (WaitForSingleObject(pi.hProcess, 150) == WAIT_OBJECT_0) {
                            GetExitCodeProcess(pi.hProcess, &rc);
                            clean_exit = TRUE;
                            break;
                        }
                    }
                    if (!clean_exit) {
                        TerminateProcess(pi.hProcess, 0);
                        WaitForSingleObject(pi.hProcess, 2000);
                        EnumWindows(enum_tty_close_cb, (LPARAM)&ctx);
                        Sleep(300);
                        click_dos_yes_dialog();
                        clean_exit = (ctx.closed > 0);
                    }
                }
            }
        } else {
            EnumWindows(enum_close_cb, (LPARAM)&ctx);
            if (WaitForSingleObject(pi.hProcess, 3500) == WAIT_OBJECT_0) {
                GetExitCodeProcess(pi.hProcess, &rc);
                clean_exit = TRUE;
            } else {
                tap_key(VK_ESCAPE);
                Sleep(300);
                keybd_event(VK_MENU, 0, 0, 0);
                tap_key(VK_F4);
                keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0);
                if (WaitForSingleObject(pi.hProcess, 1500) == WAIT_OBJECT_0) {
                    GetExitCodeProcess(pi.hProcess, &rc);
                    clean_exit = TRUE;
                } else {
                    TerminateProcess(pi.hProcess, 0);
                    WaitForSingleObject(pi.hProcess, 2000);
                    EnumWindows(enum_tty_close_cb, (LPARAM)&ctx);
                    clean_exit = (ctx.closed > 0);
                }
            }
        }
    } else {
        GetExitCodeProcess(pi.hProcess, &rc);
        clean_exit = (rc == 0);
    }

    if (is_dos) {
        struct close_ctx dctx = pre_ctx;
        int k;
        dctx.pid = pi.dwProcessId;
        dctx.closed = 0;
        for (k = 0; k < 8; k++) {
            Sleep(200);
            EnumWindows(enum_tty_close_cb, (LPARAM)&dctx);
            click_dos_yes_dialog();
        }
    }

    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    wsprintfA(msg, "EXITED %s alive=%d clean=%d rc=%lu", id, alive_after_wait ? 1 : 0, clean_exit ? 1 : 0, (unsigned long)rc);
    com1_log(msg);
    printf("%s\n", msg);
    fflush(stdout);
    return (alive_after_wait || clean_exit) ? 0 : 3;
}

static int cmd_launch_list(const char *list_path) {
    FILE *f = fopen(list_path, "r");
    char line[1024];
    int overall_rc = 0;
    if (!f) {
        fprintf(stderr, "Cannot open list %s\n", list_path);
        return 2;
    }
    while (fgets(line, sizeof(line), f)) {
        char *p = line;
        char *id, *cmd, *dir, *wms_s;
        size_t len = strlen(p);
        while (len > 0 && (p[len - 1] == '\n' || p[len - 1] == '\r')) {
            p[--len] = '\0';
        }
        if (len == 0 || p[0] == '#') continue;
        id = p;
        cmd = strchr(id, '|');
        if (!cmd) continue;
        *cmd++ = '\0';
        dir = strchr(cmd, '|');
        if (!dir) continue;
        *dir++ = '\0';
        wms_s = strchr(dir, '|');
        if (!wms_s) continue;
        *wms_s++ = '\0';
        if (cmd_launch_test(id, cmd, dir, (DWORD)atoi(wms_s)) != 0) {
            overall_rc = 1;
        }
        Sleep(400);
    }
    fclose(f);
    return overall_rc;
}

int main(int argc, char **argv) {
    const char *mode = argc > 1 ? argv[1] : "all";
    int rc = 0;
    if (strcmp(mode, "shortcut") == 0 && argc >= 4) {
        return cmd_shortcut(
            argv[2],
            argv[3],
            argc > 4 ? argv[4] : "",
            argc > 5 ? argv[5] : "",
            argc > 6 ? argv[6] : "",
            argc > 7 ? atoi(argv[7]) : 0
        );
    }
    if (strcmp(mode, "launch-test") == 0 && argc >= 4) {
        DWORD wms = argc > 5 ? (DWORD)atoi(argv[5]) : 6000;
        return cmd_launch_test(argv[2], argv[3], argc > 4 ? argv[4] : "", wms);
    }
    if (strcmp(mode, "launch-list") == 0 && argc >= 3) {
        return cmd_launch_list(argv[2]);
    }
    if (strcmp(mode, "restart") == 0) {
        com1_log("REBOOTING");
        FreeConsole();
        Sleep(50);
        return ExitWindowsEx(EWX_REBOOT, 0) ? 0 : 2;
    }
    if (strcmp(mode, "set-display") == 0) {
        DWORD w = argc > 2 ? (DWORD)atoi(argv[2]) : 1024;
        DWORD h = argc > 3 ? (DWORD)atoi(argv[3]) : 768;
        DWORD bpp = argc > 4 ? (DWORD)atoi(argv[4]) : 32;
        return cmd_set_display(w, h, bpp);
    }
    if (strcmp(mode, "install-printer") == 0) return cmd_install_printer();
    if (strcmp(mode, "pnp") == 0) return cmd_pnp();
    if (strcmp(mode, "power") == 0) return cmd_power();
    if (strcmp(mode, "audio") == 0) return cmd_audio();
    if (strcmp(mode, "net") == 0) return cmd_net("10.0.2.2", 8080, "http://retroboot.test/");
    if (strcmp(mode, "print") == 0) return cmd_print(argc > 2 ? argv[2] : "RetroBoot Print to PDF");
    if (strcmp(mode, "3dfx") == 0) return cmd_3dfx();

    if (strcmp(mode, "all-no3dfx") == 0 && argc >= 3 && argv[2][0]) {
        freopen(argv[2], "w", stdout);
        setbuf(stdout, NULL);
        com1_log("QA_STEP_PNP"); rc |= cmd_pnp();
        com1_log("QA_STEP_POWER"); rc |= cmd_power();
        com1_log("QA_STEP_AUDIO"); rc |= cmd_audio();
        com1_log("QA_STEP_NET"); rc |= cmd_net("10.0.2.2", 8080, "http://retroboot.test/");
        fflush(stdout);
        com1_log("QA_ALL_DONE");
        return rc;
    }

    if (strcmp(mode, "all") == 0 && argc >= 3 && argv[2][0]) {
        freopen(argv[2], "w", stdout);
    }
    setbuf(stdout, NULL);
    com1_log("QA_STEP_PNP"); rc |= cmd_pnp();
    com1_log("QA_STEP_POWER"); rc |= cmd_power();
    com1_log("QA_STEP_AUDIO"); rc |= cmd_audio();
    com1_log("QA_STEP_NET"); rc |= cmd_net("10.0.2.2", 8080, "http://retroboot.test/");
    com1_log("QA_STEP_3DFX"); rc |= cmd_3dfx();
    fflush(stdout);
    com1_log("QA_ALL_DONE");
    return rc;
}
