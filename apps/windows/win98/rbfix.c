/* Optional Windows 98 update for the RetroBoot LEGO Island sound wrapper.
 * Never install into Windows or replace an unrecognized local DLL. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <string.h>

#define GAME "C:\\GAMES\\LEGOISLD\\"
#define TARGET GAME "DSOUND.DLL"
#define BACKUP GAME "DSOUND.RB0"
#define STAGE GAME "RBSOUND.TMP"
#define TITLE "LEGO Island Sound Update"

static int message(const char *text, UINT type) {
    return MessageBoxA(NULL, text, TITLE, type);
}

/* Identify the two original builds by length and CRC32. */
static BOOL original(const BYTE *bytes, DWORD size) {
    DWORD crc = ~0u;
    for (DWORD i = 0; i < size; i++) {
        crc ^= bytes[i];
        for (int j = 0; j < 8; j++)
            crc = (crc >> 1) ^ ((crc & 1) ? 0xedb88320u : 0);
    }
    return (size == 86904 && ~crc == 0x5b14f60b) ||
           (size == 8704 && ~crc == 0x4651beb7);
}

static int install(void) {
    static BYTE previous[86904];
    HRSRC resource = FindResourceA(NULL, MAKEINTRESOURCEA(1), RT_RCDATA);
    DWORD size = SizeofResource(NULL, resource), n, high;
    const BYTE *dll = LockResource(LoadResource(NULL, resource));
    if (!dll || !size || size > sizeof previous)
        return 1;
    if (GetFileAttributesA(GAME "ISLE.EXE") == INVALID_FILE_ATTRIBUTES)
        goto unknown;
    HANDLE file = CreateFileA(TARGET, GENERIC_READ, FILE_SHARE_READ, NULL,
                              OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE)
        goto unknown;
    DWORD length = GetFileSize(file, &high);
    BOOL ok = length <= sizeof previous && !high &&
              ReadFile(file, previous, length, &n, NULL) && n == length;
    CloseHandle(file);
    if (!ok)
        goto unknown;
    if (size == length && !memcmp(previous, dll, size)) {
        message("The sound update is already installed.", MB_ICONINFORMATION);
        return 0;
    }
    if (!original(previous, length))
        goto unknown;
    if (message("Quit LEGO Island before continuing.\n\nUpdate sound in " GAME
                "?\nThe original file will be saved as DSOUND.RB0.",
                MB_OKCANCEL | MB_ICONQUESTION) != IDOK)
        return 2;
    file = CreateFileA(STAGE, GENERIC_WRITE, 0, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE)
        goto failed;
    ok = WriteFile(file, dll, size, &n, NULL) && n == size && FlushFileBuffers(file);
    if (!CloseHandle(file) || !ok || !MoveFileA(TARGET, BACKUP)) {
        DeleteFileA(STAGE);
        goto failed;
    }
    /* MoveFile on Win9x refuses to overwrite an existing file. */
    if (!MoveFileA(STAGE, TARGET)) {
        DeleteFileA(STAGE);
        if (!MoveFileA(BACKUP, TARGET)) {
            message("Restore DSOUND.RB0 as DSOUND.DLL in " GAME " before playing.", MB_ICONSTOP);
            return 1;
        }
        goto failed;
    }
    message("Sound updated. Start LEGO Island to play.", MB_ICONINFORMATION);
    return 0;
unknown:
    message("Could not find a supported RetroBoot sound file in " GAME
            ". No files were changed.", MB_ICONEXCLAMATION);
    return 1;
failed:
    message("Could not update sound. Close the game, check free space and check for an existing "
            "DSOUND.RB0 backup in " GAME ".", MB_ICONEXCLAMATION);
    return 1;
}

void start(void) {
    ExitProcess(install());
}
