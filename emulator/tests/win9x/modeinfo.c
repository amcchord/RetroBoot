/* Report the GDI driver's 32-bit modes and test desktop and game sizes.
 * Run after READY. CDS_TEST does not change the live desktop. */
#include "stress.h"

static void check_fullscreen(void)
{
    static const unsigned short sizes[][2] = {
        {320, 200}, {320, 240}, {400, 300}, {512, 384}, {640, 400}, {640, 480}
    };
    static const unsigned short depths[] = {0, 8, 16, 32};
    for (DWORD i = 0; i < sizeof(sizes) / sizeof(sizes[0]); ++i) {
        for (DWORD j = 0; j < sizeof(depths) / sizeof(depths[0]); ++j) {
            DEVMODEA mode = {0};
            mode.dmSize = sizeof(mode);
            mode.dmFields = DM_PELSWIDTH | DM_PELSHEIGHT;
            mode.dmPelsWidth = sizes[i][0];
            mode.dmPelsHeight = sizes[i][1];
            if (depths[j]) {
                mode.dmFields |= DM_BITSPERPEL;
                mode.dmBitsPerPel = depths[j];
            }
            LONG result = ChangeDisplaySettingsA(&mode, CDS_TEST | CDS_FULLSCREEN);
            line("fullscreen %ux%u depth %u result %ld",
                 sizes[i][0], sizes[i][1], depths[j], result);
        }
    }
}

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
    check_fullscreen();
    line("end modes");
    ExitProcess(0);
}
