/* Report the GDI driver's 32-bit modes and test the RetroBoot desktop sizes.
 * Run after READY. CDS_TEST does not change the live desktop. */
#include "stress.h"

void start(void)
{
    static const unsigned short sizes[][2] = {
        {640, 480}, {800, 600}, {1024, 768}, {1152, 870}, {1280, 1024},
        {960, 540}, {1280, 720}, {1280, 800}, {1360, 768}, {1440, 900},
        {1600, 900}, {1600, 1200}, {1680, 1050}, {1920, 1080}, {1920, 1200},
        {2560, 1440}, {2560, 1600}, {768, 1024}, {1080, 1920}
    };

    DWORD i;
    line("begin modes");
    for (i = 0; ; i++) {
        DEVMODEA mode = {0};
        mode.dmSize = sizeof(mode);
        if (!EnumDisplaySettingsA(NULL, i, &mode)) break;
        if (mode.dmBitsPerPel == 32)
            line("mode %lux%lu@%lu", mode.dmPelsWidth, mode.dmPelsHeight,
                 mode.dmDisplayFrequency);
    }
    for (i = 0; i < sizeof(sizes) / sizeof(sizes[0]); i++) {
        DEVMODEA mode = {0};
        mode.dmSize = sizeof(mode);
        mode.dmFields = DM_PELSWIDTH | DM_PELSHEIGHT | DM_BITSPERPEL;
        mode.dmPelsWidth = sizes[i][0];
        mode.dmPelsHeight = sizes[i][1];
        mode.dmBitsPerPel = 32;
        LONG result = ChangeDisplaySettingsA(&mode, CDS_TEST);
        line("test %ux%u %ld", sizes[i][0], sizes[i][1], result);
    }
    line("end modes");
    ExitProcess(0);
}
