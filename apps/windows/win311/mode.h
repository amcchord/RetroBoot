/* SPDX-License-Identifier: GPL-3.0-or-later
 * Read the RetroBoot ISA mailbox once, before Win16 GDI creates its PDEVICE.
 * Windows 3.11 cannot invalidate every existing DC on a live mode change.
 * Never change the stride under a running session.
 */
static void rb_boot_mode(void)
{
    WORD serial, w, h;
    if (inpw(0x5310) != 0x5242)
        return;
    serial = inpw(0x5312);
    w = inpw(0x5314);
    h = inpw(0x5316);
    if (!serial || serial != inpw(0x5312) || w < 640 || h < 480 ||
        (w & 7) || w > 3840 || h > 3840 || (w > 2160 && h > 2160))
        return;
    g.req_w = w;
    g.req_h = h;
}
