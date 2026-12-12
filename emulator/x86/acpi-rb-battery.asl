/*
 * RetroBoot ACPI SSDT for rb-battery (I/O port 0x5300..0x530F, GPE0 bit 0).
 * ACPI 1.0b compatible for Windows 98 SE, Windows 2000+, and Linux.
 */
DefinitionBlock ("", "SSDT", 1, "RETRO", "RBBAT   ", 0x00000001)
{
    External (\_SB, DeviceObj)

    OperationRegion (RBAT, SystemIO, 0x5300, 0x10)
    Field (RBAT, ByteAcc, NoLock, Preserve)
    {
        MAGC, 8,    /* 0x00: 0x52 ('R') when rb-battery is present */
        FLGS, 8,    /* 0x01: bit0=present, bit1=ac, bit2=chg, bit3=dischg, bit4=crit, bit5=low */
        PCNT, 8,    /* 0x02: percent 0..100 */
        BSEQ, 8,    /* 0x03: sequence counter */
        RCAP, 16,   /* 0x04: remaining capacity (mWh) */
        FCAP, 16,   /* 0x06: full / design capacity (mWh) */
        RATE, 16,   /* 0x08: present charge/discharge rate (mW) */
        VOLT, 16,   /* 0x0a: voltage (mV) */
        TTEM, 16,   /* 0x0c: time to empty (minutes) */
        BCTL, 8,    /* 0x0e: command register */
        BEVT, 8     /* 0x0f: pending event flags */
    }

    Scope (\_SB)
    {
        Device (AC0)
        {
            Name (_HID, "ACPI0003")
            Name (_PCL, Package () { \_SB })

            Method (_STA, 0, NotSerialized)
            {
                If (LEqual (MAGC, 0x52))
                {
                    Return (0x0F)
                }
                Return (0x00)
            }

            Method (_PSR, 0, NotSerialized)
            {
                If (And (FLGS, 0x02))
                {
                    Return (0x01)
                }
                Return (0x00)
            }
        }

        Device (BAT0)
        {
            Name (_HID, EisaId ("PNP0C0A"))
            Name (_UID, 0x00)
            Name (_PCL, Package () { \_SB })

            Name (BIFP, Package (0x0D)
            {
                0x00000000, /* Power Unit: mWh / mW */
                0x0000ABE0, /* Design Capacity (overwritten from FCAP) */
                0x0000ABE0, /* Last Full Charge Capacity */
                0x00000001, /* Secondary (rechargeable) */
                0x00002C88, /* Design Voltage (11400 mV) */
                0x000019C8, /* Design Capacity of Warning (15%) */
                0x00000898, /* Design Capacity of Low (5%) */
                0x000001B8, /* Granularity 1 (440 mWh = 1%) */
                0x000001B8, /* Granularity 2 */
                "RB-BAT0",  /* Model Number */
                "0001",     /* Serial Number */
                "LION",     /* Battery Type */
                "RetroBoot" /* OEM Information */
            })

            Name (BSTP, Package (0x04)
            {
                0x00000000, /* Battery State */
                0x00000000, /* Present Rate */
                0x00000000, /* Remaining Capacity */
                0x00002C88  /* Present Voltage */
            })

            Method (_STA, 0, NotSerialized)
            {
                If (LNotEqual (MAGC, 0x52))
                {
                    Return (0x00)
                }
                If (And (FLGS, 0x01))
                {
                    Return (0x1F)
                }
                Return (0x0F)
            }

            Method (_BIF, 0, NotSerialized)
            {
                Store (FCAP, Local0)
                If (LEqual (Local0, 0x00))
                {
                    Store (0xABE0, Local0)
                }
                Store (Local0, Index (BIFP, 0x01))
                Store (Local0, Index (BIFP, 0x02))
                Store (VOLT, Local1)
                If (LEqual (Local1, 0x00))
                {
                    Store (0x2C88, Local1)
                }
                Store (Local1, Index (BIFP, 0x04))
                Divide (Multiply (Local0, 0x0F), 0x64, , Local2)
                Store (Local2, Index (BIFP, 0x05))
                Divide (Multiply (Local0, 0x05), 0x64, , Local2)
                Store (Local2, Index (BIFP, 0x06))
                Return (BIFP)
            }

            Method (_BST, 0, NotSerialized)
            {
                Store (FLGS, Local0)
                Store (0x00, Local1)
                If (And (Local0, 0x08))
                {
                    Or (Local1, 0x01, Local1) /* Discharging */
                }
                If (And (Local0, 0x04))
                {
                    Or (Local1, 0x02, Local1) /* Charging */
                }
                If (And (Local0, 0x10))
                {
                    Or (Local1, 0x04, Local1) /* Critical */
                }
                Store (Local1, Index (BSTP, 0x00))
                Store (RATE, Index (BSTP, 0x01))
                Store (RCAP, Index (BSTP, 0x02))
                Store (VOLT, Index (BSTP, 0x03))
                Return (BSTP)
            }
        }
    }

    Scope (\_GPE)
    {
        Method (_E00, 0, NotSerialized)
        {
            Notify (\_SB.AC0, 0x80)
            Notify (\_SB.BAT0, 0x80)
            Notify (\_SB.BAT0, 0x81)
        }
    }
}
