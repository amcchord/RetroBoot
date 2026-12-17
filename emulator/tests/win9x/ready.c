/* Startup marker for the game runners. Keep the Windows software pointer
 * outside the comparison area even when no USB tablet is installed. */
#include "stress.h"

void start(void)
{
    POINT point;
    open_test("ready");
    EXPECT(GetSystemMetrics(SM_CXSCREEN) == 1024);
    EXPECT(GetSystemMetrics(SM_CYSCREEN) == 768);
    EXPECT(SetCursorPos(1000, 740));
    EXPECT(GetCursorPos(&point) && point.x == 1000 && point.y == 740);
    finish();
}
