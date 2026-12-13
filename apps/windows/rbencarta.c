/* Start Setup only from a mounted Encarta Encyclopedia CD. No media is bundled. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#if RB_ENCARTA == 97
#define EDITION "97"
#elif RB_ENCARTA == 98
#define EDITION "98"
#else
#error Define RB_ENCARTA as 97 or 98.
#endif

#define TITLE "Install Encarta " EDITION

static BOOL is_file(const char *path)
{
    DWORD attr = GetFileAttributesA(path);
    return attr != INVALID_FILE_ATTRIBUTES && !(attr & FILE_ATTRIBUTE_DIRECTORY);
}

static int launch(void)
{
    char drive[] = "D:\\";
    char marker[] = "D:\\ENC" EDITION ".CD1";
    char setup[] = "D:\\SETUP.EXE";
    char volume[MAX_PATH];
    STARTUPINFOA startup;
    PROCESS_INFORMATION process;
    DWORD mode = SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOOPENFILEERRORBOX);

    do {
        for (drive[0] = 'A'; drive[0] <= 'Z'; drive[0]++) {
            if (GetDriveTypeA(drive) != DRIVE_CDROM ||
                !GetVolumeInformationA(drive, volume, sizeof(volume), NULL, NULL, NULL, NULL, 0) ||
                lstrcmpiA(volume, "ENC" EDITION "ENC") != 0)
                continue;

            marker[0] = setup[0] = drive[0];
            if (!is_file(marker) || !is_file(setup))
                continue;

            /* Use an absolute executable path and give Setup the CD as its
             * working directory. The child keeps the original error mode. */
            SetErrorMode(mode);
            ZeroMemory(&startup, sizeof(startup));
            startup.cb = sizeof(startup);
            if (CreateProcessA(setup, NULL, NULL, NULL, FALSE, 0, NULL, drive,
                               &startup, &process)) {
                CloseHandle(process.hThread);
                CloseHandle(process.hProcess);
                return 0;
            }
            MessageBoxA(NULL, "Windows could not start Encarta Setup. Check the disc and try again.",
                        TITLE, MB_OK | MB_ICONEXCLAMATION);
            return 1;
        }
    } while (MessageBoxA(NULL, "Insert your Encarta " EDITION " Encyclopedia CD or mount "
                         "its disc image, then click Retry.", TITLE,
                         MB_RETRYCANCEL | MB_ICONINFORMATION) == IDRETRY);
    return 2;
}

void start(void)
{
    ExitProcess(launch());
}
