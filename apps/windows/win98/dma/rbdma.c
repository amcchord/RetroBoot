/* Opt-in Windows 98 SE IDE migration. Run inside Windows on a RetroBoot PC.
 * Only create a previously absent primary master policy. Never edit the active
 * status in Enum, change other channels, or override a user's explicit choice.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#define TITLE "RetroBoot IDE transfers"
#define PCI_ID "VEN_8086&DEV_7010&SUBSYS_11001AF4&REV_00"
#define ADDRESS "BUS_00&DEV_01&FUNC_01"
#define CLASS "System\\CurrentControlSet\\Services\\Class\\hdc\\"
#define PRIMARY CLASS "0001"
#define CHILD "PCI&" PCI_ID "&" ADDRESS
#define DRIVE "Enum\\ESDI\\GENERIC_IDE__DISK_TYPE95_\\MF&CHILD0000&" CHILD "00"
#define SWITCH "IDEDMADRIVE0"
#define ACTIVE "DMACurrentlyUsed"
#define MARK "RetroBootDMA1"

enum value { INVALID = -2, ABSENT, OFF, ON };

static int message(const char *s, UINT type)
{
    return MessageBoxA(NULL, s, TITLE, type);
}

static BOOL query(HKEY key, const char *name, DWORD kind, const BYTE *value, DWORD length)
{
    DWORD type, size = 128;
    BYTE buf[128];

    if (RegQueryValueExA(key, name, NULL, &type, buf, &size) != ERROR_SUCCESS ||
        type != kind || size != length)
        return FALSE;
    for (DWORD i = 0; i < length; i++)
        if (buf[i] != value[i])
            return FALSE;
    return TRUE;
}

static BOOL text(const char *path, const char *name, const char *value)
{
    HKEY key;
    if (RegOpenKeyExA(HKEY_LOCAL_MACHINE, path, 0, KEY_READ, &key) != ERROR_SUCCESS)
        return FALSE;
    BOOL ok = query(key, name, REG_SZ, (const BYTE *)value, lstrlenA(value) + 1);
    RegCloseKey(key);
    return ok;
}

static enum value read_setting(HKEY key, const char *name)
{
    BYTE value;
    DWORD type, size = 1;
    LONG err = RegQueryValueExA(key, name, NULL, &type, &value, &size);

    if (err == ERROR_FILE_NOT_FOUND)
        return ABSENT;
    if (err || type != REG_BINARY || size != 1 || value > 1)
        return INVALID;
    return (enum value)value;
}

static BOOL supported(HKEY drive)
{
    OSVERSIONINFOA version = { .dwOSVersionInfoSize = sizeof version };
    HKEY ios;
    unsigned short signature;
    if (!GetVersionExA(&version) || version.dwPlatformId != VER_PLATFORM_WIN32_WINDOWS ||
        version.dwMajorVersion != 4 || version.dwMinorVersion != 10 ||
        LOWORD(version.dwBuildNumber) != 2222)
        return FALSE;
    /* Require the RetroBoot display port and the stock PIIX3 primary channel. */
    __asm__ __volatile__("inw %1,%0" : "=a"(signature) : "d"((unsigned short)0x5310));
    if (signature != 0x5242 ||
        !text("Enum\\PCI\\" PCI_ID "\\" ADDRESS, "Driver", "hdc\\0000") ||
        !text(CLASS "0000", "MatchingDeviceId", "PCI\\VEN_8086&DEV_7010") ||
        !text("Enum\\MF\\CHILD0000\\" CHILD, "Driver", "hdc\\0001") ||
        !text(PRIMARY, "MatchingDeviceId", "MF\\GOODPRIMARY") ||
        !text(PRIMARY, "ProviderName", "Microsoft") ||
        !text(PRIMARY, "PortDriver", "ESDI_506.pdr") ||
        !text(DRIVE, "CurrentDriveLetterAssignment", "C") ||
        !text(DRIVE, "Class", "DiskDrive") ||
        read_setting(drive, "IDEMaster") != ON ||
        read_setting(drive, "DeviceType") != OFF ||
        (read_setting(drive, "Removable") != OFF &&
         read_setting(drive, "Removable") != ABSENT))
        return FALSE;
    if (RegOpenKeyExA(HKEY_LOCAL_MACHINE, "System\\CurrentControlSet\\Services\\VxD\\IOS",
                      0, KEY_READ, &ios) != ERROR_SUCCESS)
        return FALSE;
    BOOL ok = read_setting(ios, "NoIDE") == ABSENT;
    RegCloseKey(ios);
    return ok;
}

static BOOL set_one(HKEY key, const char *name)
{
    const BYTE one = 1;
    return RegSetValueExA(key, name, 0, REG_BINARY, &one, 1) == ERROR_SUCCESS &&
           read_setting(key, name) == ON;
}

static int migrate(HKEY primary, HKEY drive)
{
    enum value policy = read_setting(primary, SWITCH);
    enum value active = read_setting(drive, ACTIVE);
    enum value marker = read_setting(primary, MARK);
    BOOL restore = policy == ON && marker == ON;

    if (!supported(drive) || (active != OFF && active != ON))
        return 2;
    if (!restore && (policy != ABSENT || active != OFF || marker != ABSENT)) {
        message("This disk already has a transfer setting. Nothing changed.\n\n"
                "Use Device Manager to review the DMA setting for drive C.", MB_ICONINFORMATION);
        return 0;
    }
    const char *question = restore ?
        "Restore the previous IDE setting for drive C?\n\n"
        "Windows will choose the transfer mode after you restart." :
        "Enable DMA for drive C?\n\n"
        "This lets the IDE controller transfer data without waiting for the processor "
        "to copy each word. Restart Windows after the change. "
        "Run this tool again to restore the previous setting.";
    if (message(question, MB_YESNO | MB_DEFBUTTON2 | MB_ICONQUESTION) != IDYES)
        return 0;
    if (read_setting(primary, SWITCH) != policy || read_setting(primary, MARK) != marker ||
        read_setting(drive, ACTIVE) != active)
        return 2;

    if (restore) {
        if (RegDeleteValueA(primary, SWITCH) || read_setting(primary, SWITCH) != ABSENT ||
            RegDeleteValueA(primary, MARK))
            return 1;
    } else {
        if (!set_one(primary, MARK))
            return 1;
        if (!set_one(primary, SWITCH)) {
            if (read_setting(primary, SWITCH) == ABSENT)
                RegDeleteValueA(primary, MARK);
            return 1;
        }
    }
    if (RegFlushKey(primary))
        return 1;
    message("Save your work and restart Windows to apply the change.", MB_ICONINFORMATION);
    return 0;
}

void start(void)
{
    HKEY primary, drive;
    int status = 2;
    if (!RegOpenKeyExA(HKEY_LOCAL_MACHINE, DRIVE, 0, KEY_READ, &drive)) {
        if (!RegOpenKeyExA(HKEY_LOCAL_MACHINE, PRIMARY, 0, KEY_READ | KEY_SET_VALUE, &primary)) {
            status = migrate(primary, drive);
            RegCloseKey(primary);
        }
        RegCloseKey(drive);
    }
    if (status == 2)
        message("This tool requires Windows 98 SE and the original RetroBoot IDE driver "
                "and disk layout. Nothing changed.", MB_ICONEXCLAMATION);
    if (status == 1)
        message("Windows could not finish the change. Check drive C in Device Manager "
                "before restarting.", MB_ICONEXCLAMATION);
    ExitProcess(status);
}
