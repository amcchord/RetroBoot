/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * RetroBoot x86 Wi-Fi PCI card (rb-wifi-pci).
 *
 * Models a PCI 802.11b wireless adapter connected to RetroBoot hostd's
 * /run/retroboot/airport.sock JSON bridge (hello, state, scan, join, leave)
 * and QEMU's netdev packet backend:
 *   - model=orinoco (default): Lucent/Agere ORiNOCO PCI Adapter (11C1:AB20),
 *     128-byte PCI I/O BAR0 exposing the Lucent PCI-to-PCMCIA bridge
 *     (0x00..0x3F) + Hermes-I registers (0x40..0x7F) and PCI PM/VPD
 *     capabilities for WLLUC41 (Win95) and WLLUC48 (Win98SE), with
 *     direct 16-bit Hermes-I fallback at 0x00..0x3E for WVLAN42/43
 *     (DOS/Win3.11) without firmware download.
 *   - model=prism25: Intersil Prism 2.5 PCI (1260:3873, subsys 1186:3700),
 *     4 KiB PCI MMIO BAR0 with 32-bit register spacing and PCICOR at 0x4C.
 *
 * Copyright (c) 2026 RetroBoot contributors
 */

#include "qemu/osdep.h"
#include "qapi/error.h"
#include "hw/core/qdev-properties.h"
#include "hw/core/qdev-properties-system.h"
#include "hw/net/rb_wifi_pci.h"
#include "hw/pci/pci.h"
#include "migration/vmstate.h"
#include "qemu/cutils.h"
#include "qemu/error-report.h"
#include "qemu/log.h"
#include "qemu/module.h"
#include "qobject/qdict.h"
#include "qobject/qjson.h"
#include "qobject/qlist.h"

/* Hermes / Prism register offsets (16-bit register space) */
#define H_CMD        0x00
#define H_PARAM0     0x02
#define H_PARAM1     0x04
#define H_PARAM2     0x06
#define H_STATUS     0x08
#define H_RESP0      0x0a
#define H_RESP1      0x0c
#define H_RESP2      0x0e
#define H_INFOFID    0x10
#define H_CONTROL    0x14
#define H_SELECT0    0x18
#define H_SELECT1    0x1a
#define H_OFFSET0    0x1c
#define H_OFFSET1    0x1e
#define H_RXFID      0x20
#define H_ALLOCFID   0x22
#define H_TXCOMPLFID 0x24
#define H_SWSUPPORT0 0x28
#define H_SWSUPPORT1 0x2a
#define H_SWSUPPORT2 0x2c
#define H_EVSTAT     0x30
#define H_INTEN      0x32
#define H_EVACK      0x34
#define H_DATA0      0x36
#define H_DATA1      0x38
#define H_AUXPAGE    0x3a
#define H_AUXOFFSET  0x3c
#define H_AUXDATA    0x3e

/* Prism 2.5 PCI-only registers in 32-bit spaced BAR0 */
#define P2_PCICOR    0x4c
#define P2_PCIHCR    0x5c

/* Lucent/Agere ORiNOCO PCI-to-PCMCIA bridge registers (BAR0 0x00..0x3F) */
#define LB_SLOTCTL   0x1c
#define LB_CARDCTL   0x20
#define LB_INTEN     0x24
#define LB_GPIO      0x30
#define LB_ATTR_ADDR 0x38
#define LB_ATTR_DATA 0x3c

#define RB_PM_CAP_OFF  0x40
#define RB_VPD_CAP_OFF 0x48

#define EV_RX        0x0001
#define EV_TX        0x0002
#define EV_TXEXC     0x0004
#define EV_ALLOC     0x0008
#define EV_CMD       0x0010
#define EV_INFO      0x0080
#define EV_TICK      0x8000

#define OFF_ERR      0x4000

#define CMD_INIT     0x00
#define CMD_ENABLE   0x01
#define CMD_DISABLE  0x02
#define CMD_DIAG     0x03
#define CMD_ALLOC    0x0a
#define CMD_TX       0x0b
#define CMD_NOTIFY   0x10
#define CMD_INQUIRE  0x11
#define CMD_ACCESS   0x21
#define CMD_DOWNLD   0x22
#define CMD_READMIF  0x30
#define CMD_WRITEMIF 0x31
#define CMD_TEST     0x38

#define FID_BASE      0x0400
#define INFO_FID0     0x0200
#define INFO_FID1     0x0280
#define RX_FID        0x0300
#define FID_STEP      0x0080
#define MAX_FID_BYTES 0x0a00

#define AP_BRIDGE_VERSION 1
#define AP_RX_LINE_MAX    65536
#define AP_TX_QUEUE_MAX   65536

static void G_GNUC_PRINTF(2, 3) wifi_trace(RBWifiPCIState *s,
                                            const char *fmt, ...)
{
    va_list ap;
    char buf[512];

    if (!s->trace) {
        return;
    }
    if (s->trace_count >= s->trace_limit) {
        if (s->trace_count == s->trace_limit) {
            qemu_log("rb-wifi-pci trace-limit %u reached\n", s->trace_limit);
            s->trace_count++;
        }
        return;
    }
    va_start(ap, fmt);
    vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    s->trace_count++;
    qemu_log("rb-wifi-pci t=%" PRId64 " %s\n",
             qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), buf);
}

static void put16(uint8_t *p, uint16_t v)
{
    p[0] = v;
    p[1] = v >> 8;
}

static uint16_t ram_read16(RBWifiPCIState *s, uint32_t addr)
{
    uint32_t key = addr >> 12;
    uint8_t *p = g_hash_table_lookup(s->ram, GUINT_TO_POINTER(key + 1));

    if (!p) {
        return 0xffff;
    }
    return p[addr & 0xfff] | (p[(addr + 1) & 0xfff] << 8);
}

static void ram_write16(RBWifiPCIState *s, uint32_t addr, uint16_t v)
{
    uint32_t key = addr >> 12;
    uint8_t *p = g_hash_table_lookup(s->ram, GUINT_TO_POINTER(key + 1));

    if (!p) {
        p = g_malloc0(4096);
        g_hash_table_insert(s->ram, GUINT_TO_POINTER(key + 1), p);
    }
    p[addr & 0xfff] = v;
    p[(addr + 1) & 0xfff] = v >> 8;
}

static void rec_set(RBWifiRecord *r, uint16_t type, const void *data, size_t n)
{
    r->type = type;
    n = MIN(n, sizeof(r->data));
    memset(r->data, 0, sizeof(r->data));
    if (data && n) {
        memcpy(r->data, data, n);
    }
    r->len = (n + 1) / 2 + 1;
}

static void rec_words(RBWifiRecord *r, uint16_t type, const uint16_t *w,
                      unsigned nbytes)
{
    uint8_t b[64];

    for (unsigned i = 0; i < nbytes / 2 && i < 32; i++) {
        put16(b + 2 * i, w[i]);
    }
    rec_set(r, type, b, nbytes);
}

static void rec_idstring(RBWifiRecord *r, uint16_t type, const uint8_t *ssid,
                         unsigned n)
{
    uint8_t b[34];

    memset(b, 0, sizeof(b));
    n = MIN(n, 32);
    put16(b, n);
    if (n && ssid) {
        memcpy(b + 2, ssid, n);
    }
    rec_set(r, type, b, sizeof(b));
}

typedef struct WifiDefault {
    uint16_t rid;
    uint16_t nbytes;
    uint16_t words[17];
} WifiDefault;

static const WifiDefault wifi_defaults[] = {
    { 0xfc00, 2, { 1 } },          /* port type: BSS */
    { 0xfc02, 34, { 0 } },         /* desired SSID: any */
    { 0xfc03, 2, { 3 } },          /* own channel */
    { 0xfc04, 34, { 0 } },         /* own SSID */
    { 0xfc05, 2, { 0 } },          /* ATIM window */
    { 0xfc06, 2, { 1 } },          /* system scale */
    { 0xfc07, 2, { 2304 } },       /* max data length */
    { 0xfc09, 2, { 0 } },          /* PM enabled */
    { 0xfc0b, 2, { 1 } },          /* multicast receive */
    { 0xfc0c, 2, { 100 } },        /* max sleep duration */
    { 0xfc0d, 2, { 100 } },        /* PM holdover */
    { 0xfc0e, 34, { 0 } },         /* own name */
    { 0xfc10, 2, { 1 } },          /* own DTIM period */
    { 0xfc17, 2, { 0 } },          /* alt retry count */
    { 0xfc18, 2, { 0 } },          /* card sleep mode */
    { 0xfc20, 2, { 0 } },          /* WEP enabled */
    { 0xfc21, 2, { 1 } },          /* authentication: open */
    { 0xfc22, 2, { 0 } },          /* drop unencrypted */
    { 0xfc23, 2, { 0 } },          /* tx key */
    { 0xfc24, 2, { 0 } },          /* default keys / key0 */
    { 0xfc25, 2, { 0 } },          /* key1 */
    { 0xfc28, 2, { 0 } },          /* Prism2 WEP flags */
    { 0xfc2a, 2, { 1 } },          /* Prism2 auth type */
    { 0xfc80, 0, { 0 } },          /* group addresses */
    { 0xfc81, 2, { 0 } },          /* create IBSS */
    { 0xfc82, 2, { 2346 } },       /* fragmentation threshold */
    { 0xfc83, 2, { 2347 } },       /* RTS threshold */
    { 0xfc84, 2, { 3 } },          /* tx rate control (auto) */
    { 0xfc85, 2, { 0 } },          /* promiscuous */
    { 0xfc86, 2, { 0 } },          /* short preamble */
    { 0xfcb1, 2, { 0 } },          /* multicast pm */
    { 0xfcb2, 2, { 0 } },          /* soft reset / config */
    { 0xfd03, 10, { 0, 3, 1, 1, 4 } },  /* CFI / card-driver compat ranges */
    { 0xfd09, 10, { 0, 6, 1, 1, 2 } },  /* HCF firmware compat ranges */
    { 0xfd10, 2, { 0x07ff } },          /* channel list: 1-11 */
    { 0xfd11, 4, { 0x0001, 0x0010 } },  /* regulatory domains: FCC */
    { 0xfd14, 2, { 0 } },               /* microwave robustness / card options */
    { 0xfd21, 10, { 0, 4, 1, 1, 20 } }, /* PRI / STA supplier ranges */
    { 0xfd22, 10, { 0, 4, 1, 1, 20 } }, /* STA supplier ranges */
    { 0xfd23, 10, { 1, 1, 1, 1, 20 } }, /* MFI actor ranges */
    { 0xfd45, 2, { 100 } },        /* beacon interval */
    { 0xfd48, 2, { 7 } },          /* short retry limit */
    { 0xfd49, 2, { 4 } },          /* long retry limit */
    { 0xfd4a, 2, { 512 } },        /* max tx lifetime */
    { 0xfd4b, 2, { 512 } },        /* max rx lifetime */
    { 0xfd4c, 2, { 0 } },          /* CF pollable */
    { 0xfd4f, 2, { 1 } },          /* privacy option implemented */
    { 0xfd51, 6, { 0x0800, 0x0000, 0x1000 } }, /* download buffer */
    { 0xfdc2, 2, { 1 } },          /* power state: awake */
};

static bool rid_read(RBWifiPCIState *s, uint16_t rid, RBWifiRecord *r)
{
    uint8_t b[64];
    RBWifiRecord *cfg = g_hash_table_lookup(s->cfg, GUINT_TO_POINTER(rid));

    memset(b, 0, sizeof(b));
    switch (rid) {
    case 0xfd00: /* Prism2 NICID */
        put16(b, s->is_prism25 ? 0x8013 : s->nic_id);
        put16(b + 2, 1); put16(b + 4, 1); put16(b + 6, 0);
        rec_set(r, rid, b, 8);
        return true;
    case 0xfd01: /* Prism2 PRIID (4 words) / Hermes-I compat RID (3 words) */
        if (s->is_prism25) {
            put16(b, 0x15); put16(b + 2, 4);
            put16(b + 4, s->pri_major); put16(b + 6, s->pri_minor);
            rec_set(r, rid, b, 8);
        } else {
            put16(b, 0x15); put16(b + 2, s->pri_major);
            put16(b + 4, s->pri_minor);
            rec_set(r, rid, b, 6);
        }
        return true;
    case 0xfd02: /* Hermes PRI / Prism2 STAID */
        if (s->is_prism25) {
            put16(b, s->sta_comp); put16(b + 2, 1);
            put16(b + 4, s->sta_major); put16(b + 6, s->sta_minor);
        } else {
            put16(b, 0x15); put16(b + 2, 1);
            put16(b + 4, s->pri_major); put16(b + 6, s->pri_minor);
        }
        rec_set(r, rid, b, 8);
        return true;
    case 0xfd0a: /* serial number */
        memcpy(b, "RBWIFI000001", 12);
        rec_set(r, rid, b, 12);
        return true;
    case 0xfd0b: /* Hermes NICID */
        put16(b, s->nic_id); put16(b + 2, 1); put16(b + 4, 1); put16(b + 6, 0);
        rec_set(r, rid, b, 8);
        return true;
    case 0xfd20: /* Hermes STAID / Prism2 CURRENTSSID */
        if (s->is_prism25) {
            rec_idstring(r, rid, s->linked ? s->cur_ssid : NULL,
                         s->linked ? s->cur_ssid_len : 0);
        } else if (s->sta_running) {
            put16(b, s->sta_comp); put16(b + 2, 1);
            put16(b + 4, s->sta_major); put16(b + 6, s->sta_minor);
            rec_set(r, rid, b, 8);
        } else {
            put16(b, 0x15); put16(b + 2, 1);
            put16(b + 4, s->pri_major); put16(b + 6, s->pri_minor);
            rec_set(r, rid, b, 8);
        }
        return true;
    case 0xfc01: /* own MAC address unless overridden */
        if (cfg) {
            break;
        }
        rec_set(r, rid, s->mac, 6);
        return true;
    case 0xfd40: /* port status: 1 disabled, 2 searching, 3 IBSS, 4 ESS */
        put16(b, s->port_enabled ? (s->linked ? (s->ibss ? 3 : 4) : 2) : 1);
        rec_set(r, rid, b, 2);
        return true;
    case 0xfd41: /* current SSID */
        rec_idstring(r, rid, s->linked ? s->cur_ssid : NULL,
                     s->linked ? s->cur_ssid_len : 0);
        return true;
    case 0xfd42: /* current BSSID */
        rec_set(r, rid, s->linked ? s->cur_bssid : b, 6);
        return true;
    case 0xfd43: /* comms quality */
        if (s->linked) {
            int q = s->cur_signal - s->cur_noise;
            put16(b, MAX(0, MIN(92, q)));
            put16(b + 2, s->cur_signal + 0x95);
            put16(b + 4, s->cur_noise + 0x95);
        }
        rec_set(r, rid, b, 6);
        return true;
    case 0xfd44: /* current TX rate */
        put16(b, s->linked ? (s->is_prism25 ? 0x08 : 11) : 0);
        rec_set(r, rid, b, 2);
        return true;
    case 0xfdc1: /* current channel */
        put16(b, s->linked ? s->cur_channel : 0);
        rec_set(r, rid, b, 2);
        return true;
    default:
        break;
    }
    if (cfg) {
        *r = *cfg;
        return true;
    }
    for (unsigned i = 0; i < ARRAY_SIZE(wifi_defaults); i++) {
        if (wifi_defaults[i].rid == rid) {
            rec_words(r, rid, wifi_defaults[i].words, wifi_defaults[i].nbytes);
            return true;
        }
    }
    return false;
}

static uint8_t *bap_object(RBWifiPCIState *s, uint16_t id, unsigned *size)
{
    if (id >= 0xfc00) {
        RBWifiRecord *r = &s->ridbuf;
        if (r->type != id) {
            if (!rid_read(s, id, r)) {
                r->type = id;
                r->len = 0;
            }
        }
        *size = sizeof(r->data) + 4;
        return NULL;
    }
    if (id == RX_FID) {
        *size = sizeof(s->rx_buf);
        return s->rx_buf;
    }
    if (id == INFO_FID0 || id == INFO_FID1) {
        *size = sizeof(s->info_buf[0]);
        return s->info_buf[id == INFO_FID1];
    }
    if (id >= FID_BASE && (id - FID_BASE) % FID_STEP == 0) {
        unsigned slot = (id - FID_BASE) / FID_STEP;
        if (slot < RB_WIFI_MAX_FIDS && s->fid_used[slot]) {
            *size = MAX_FID_BYTES;
            return s->fid_data[slot];
        }
    }
    *size = 0;
    return NULL;
}

static uint16_t ridbuf_word(RBWifiPCIState *s, unsigned off)
{
    RBWifiRecord *r = &s->ridbuf;
    if (off == 0) {
        return r->len;
    }
    if (off == 2) {
        return r->type;
    }
    off -= 4;
    if (off + 1 < sizeof(r->data)) {
        return r->data[off] | (r->data[off + 1] << 8);
    }
    return 0;
}

static void ridbuf_put(RBWifiPCIState *s, unsigned off, uint16_t v)
{
    RBWifiRecord *r = &s->ridbuf;
    if (off == 0) {
        r->len = v;
    } else if (off == 2) {
        r->type = v;
    } else if (off - 4 + 1 < sizeof(r->data)) {
        r->data[off - 4] = v;
        r->data[off - 3] = v >> 8;
    }
}

static uint16_t bap_read(RBWifiPCIState *s, int n, unsigned width, unsigned lane)
{
    uint16_t sel = s->regs[(H_SELECT0 + 2 * n) / 2];
    uint16_t word_off = s->bap_off[n] & ~1u;
    unsigned off = (width == 1) ? (word_off + (lane & 1u)) : word_off;
    unsigned size;
    uint8_t *obj;
    uint16_t v = 0;

    if (s->regs[(H_OFFSET0 + 2 * n) / 2] & OFF_ERR) {
        return 0;
    }
    obj = bap_object(s, sel, &size);
    if (sel >= 0xfc00) {
        v = ridbuf_word(s, word_off);
        if (width == 1) {
            v = (off & 1) ? v >> 8 : v & 0xff;
        }
    } else if (obj && off + width <= size) {
        v = obj[off] | (width == 2 ? obj[off + 1] << 8 : 0);
    }
    s->bap_off[n] = (width == 1 && !(lane & 1u)) ? (word_off + 1u) :
                    (word_off + 2u);
    return v;
}

static void bap_write(RBWifiPCIState *s, int n, uint16_t v, unsigned width,
                      unsigned lane)
{
    uint16_t sel = s->regs[(H_SELECT0 + 2 * n) / 2];
    uint16_t word_off = s->bap_off[n] & ~1u;
    unsigned off = (width == 1) ? (word_off + (lane & 1u)) : word_off;
    unsigned size;
    uint8_t *obj = bap_object(s, sel, &size);

    if (sel >= 0xfc00) {
        if (off == 0) {
            memset(&s->ridbuf, 0, sizeof(s->ridbuf));
            s->ridbuf.type = sel;
        }
        if (width == 1) {
            uint16_t w = ridbuf_word(s, word_off);
            v = (off & 1) ? (w & 0x00ff) | (v << 8) : (w & 0xff00) | (v & 0xff);
        }
        ridbuf_put(s, word_off, v);
    } else if (obj && off + width <= size) {
        obj[off] = v;
        if (width == 2) {
            obj[off + 1] = v >> 8;
        }
        if (sel >= FID_BASE &&
            off + width > s->fid_len[(sel - FID_BASE) / FID_STEP]) {
            s->fid_len[(sel - FID_BASE) / FID_STEP] = off + width;
        }
    }
    s->bap_off[n] = (width == 1 && !(lane & 1u)) ? (word_off + 1u) :
                    (word_off + 2u);
}

static void wifi_update_irq(RBWifiPCIState *s)
{
    bool mask = !s->bridge_mode || (s->bridge_inten & 3u) != 0;
    bool level = mask && (s->regs[H_EVSTAT / 2] & s->regs[H_INTEN / 2]) != 0;

    if (level != s->irq_level) {
        wifi_trace(s, "irq level=%d evstat=0x%04x inten=0x%04x", level,
                   s->regs[H_EVSTAT / 2], s->regs[H_INTEN / 2]);
        s->irq_level = level;
    }
    pci_set_irq(PCI_DEVICE(s), level);
}

static void wifi_event(RBWifiPCIState *s, uint16_t ev)
{
    s->regs[H_EVSTAT / 2] |= ev;
    wifi_update_irq(s);
}

static int fid_alloc(RBWifiPCIState *s)
{
    for (int i = 0; i < RB_WIFI_MAX_FIDS; i++) {
        int slot = (s->fid_next + i) % RB_WIFI_MAX_FIDS;
        if (!s->fid_used[slot]) {
            s->fid_used[slot] = true;
            s->fid_len[slot] = 0;
            memset(s->fid_data[slot], 0, MAX_FID_BYTES);
            s->fid_next = slot + 1;
            return FID_BASE + slot * FID_STEP;
        }
    }
    return -1;
}

static void card_reset(RBWifiPCIState *s)
{
    memset(s->regs, 0, sizeof(s->regs));
    memset(s->fid_used, 0, sizeof(s->fid_used));
    s->bap_off[0] = s->bap_off[1] = 0;
    s->port_enabled = false;
    s->linked = false;
    s->aux_enabled = false;
    s->info_count = 0;
    s->scan_pending = false;
    s->scan_wait = false;
    s->rx_pending = false;
    s->txf_count = 0;
    s->reclaim_count = 0;
    s->lost = false;
    s->ibss = false;
    s->cur_ssid_len = 0;
    if (s->assoc_timer) {
        timer_del(s->assoc_timer);
        timer_del(s->scan_timer);
    }
    wifi_update_irq(s);
}

/* Host bridge (AF_UNIX JSON protocol matching hostd/retroboot/airport/bridge.py) */
static void bridge_flush(RBWifiPCIState *s);

static gboolean bridge_writable(void *do_not_use, GIOCondition cond,
                                void *opaque)
{
    RBWifiPCIState *s = opaque;

    s->tx_watch = 0;
    if (!(cond & (G_IO_HUP | G_IO_ERR | G_IO_NVAL))) {
        bridge_flush(s);
    }
    return G_SOURCE_REMOVE;
}

static void bridge_flush(RBWifiPCIState *s)
{
    while (s->bridge_open && s->txq->len) {
        int n = qemu_chr_fe_write(&s->chr, (const uint8_t *)s->txq->str,
                                  MIN(s->txq->len, 4096));
        if (!s->bridge_open) {
            return;
        }
        if (n <= 0) {
            if (!s->tx_watch) {
                s->tx_watch = qemu_chr_fe_add_watch(&s->chr,
                                                    G_IO_OUT | G_IO_HUP,
                                                    bridge_writable, s);
            }
            return;
        }
        g_string_erase(s->txq, 0, MIN((gsize)n, s->txq->len));
    }
}

static void G_GNUC_PRINTF(2, 3) bridge_send(RBWifiPCIState *s,
                                             const char *fmt, ...)
{
    va_list ap;

    if (!s->bridge_open) {
        return;
    }
    if (s->txq->len > AP_TX_QUEUE_MAX) {
        wifi_trace(s, "bridge transmit queue full; message dropped");
        return;
    }
    va_start(ap, fmt);
    g_string_append_vprintf(s->txq, fmt, ap);
    va_end(ap);
    g_string_append_c(s->txq, '\n');
    bridge_flush(s);
}

static void hex_of(char *out, const uint8_t *b, unsigned n)
{
    for (unsigned i = 0; i < n; i++) {
        snprintf(out + 2 * i, 3, "%02x", b[i]);
    }
    out[2 * n] = 0;
}

static int hex_parse(const char *in, uint8_t *out, unsigned max)
{
    unsigned n = 0;

    if (!in) {
        return 0;
    }
    while (in[0] && in[1]) {
        unsigned v;
        if (n >= max || sscanf(in, "%2x", &v) != 1 ||
            !g_ascii_isxdigit(in[0]) || !g_ascii_isxdigit(in[1])) {
            return -1;
        }
        out[n++] = v;
        in += 2;
    }
    return in[0] ? -1 : (int)n;
}

static bool mac_parse(const char *in, uint8_t *out)
{
    unsigned b[6];
    if (!in || sscanf(in, "%2x:%2x:%2x:%2x:%2x:%2x", &b[0], &b[1], &b[2],
                      &b[3], &b[4], &b[5]) != 6) {
        return false;
    }
    for (int i = 0; i < 6; i++) {
        out[i] = b[i];
    }
    return true;
}

static RBWifiRecord *cfg_rec(RBWifiPCIState *s, uint16_t rid)
{
    return g_hash_table_lookup(s->cfg, GUINT_TO_POINTER(rid));
}

static uint16_t cfg_word(RBWifiPCIState *s, uint16_t rid, uint16_t dflt)
{
    RBWifiRecord *r = cfg_rec(s, rid);

    if (!r || r->len < 2) {
        return dflt;
    }
    return r->data[0] | (r->data[1] << 8);
}

static unsigned desired_ssid(RBWifiPCIState *s, uint8_t *out)
{
    RBWifiRecord *want = cfg_rec(s, 0xfc02);
    unsigned n = (want && want->len >= 2) ? MIN(want->data[0], 32) : 0;

    if (n) {
        memcpy(out, want->data + 2, n);
    }
    return n;
}

static bool ibss_mode(RBWifiPCIState *s)
{
    return cfg_word(s, 0xfc00, 1) == 3 || cfg_word(s, 0xfc81, 0) != 0;
}

static bool wep_enabled(RBWifiPCIState *s)
{
    if (s->is_prism25 && (cfg_word(s, 0xfc28, 0) & 0x01)) {
        return true;
    }
    return cfg_word(s, 0xfc20, 0) != 0;
}

static void bridge_send_state(RBWifiPCIState *s)
{
    uint8_t ssid[32];
    char hex[65];
    unsigned n = desired_ssid(s, ssid);

    hex_of(hex, ssid, n);
    bridge_send(s,
        "{\"type\":\"state\",\"enabled\":%s,\"mode\":\"%s\",\"desired\":\"%s\"}",
        s->port_enabled ? "true" : "false", ibss_mode(s) ? "ibss" : "bss", hex);
}

static void bridge_send_join(RBWifiPCIState *s)
{
    uint8_t ssid[32];
    char hex[65];
    unsigned n = desired_ssid(s, ssid);

    hex_of(hex, ssid, n);
    s->join_seq = ++s->seq;
    bridge_send(s, "{\"type\":\"join\",\"seq\":%u,\"ssid\":\"%s\",\"wep\":%s}",
                s->join_seq, hex, wep_enabled(s) ? "true" : "false");
}

static void info_queue(RBWifiPCIState *s, uint16_t type, const uint8_t *data,
                       unsigned nbytes)
{
    RBWifiInfo *q;

    if (s->info_count >= RB_WIFI_INFO_QUEUE) {
        return;
    }
    q = &s->info_q[(s->info_head + s->info_count) % RB_WIFI_INFO_QUEUE];
    q->type = type;
    q->nbytes = MIN(nbytes, sizeof(q->data));
    memcpy(q->data, data, q->nbytes);
    s->info_count++;
    timer_mod(s->info_timer, qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL) + 1);
}

static void info_deliver(void *opaque)
{
    RBWifiPCIState *s = opaque;
    RBWifiInfo *q;
    uint8_t *buf;
    uint16_t fid;

    if (!s->info_count || (s->regs[H_EVSTAT / 2] & EV_INFO)) {
        return;
    }
    q = &s->info_q[s->info_head];
    s->info_head = (s->info_head + 1) % RB_WIFI_INFO_QUEUE;
    s->info_count--;
    s->info_toggle ^= 1;
    fid = s->info_toggle ? INFO_FID1 : INFO_FID0;
    buf = s->info_buf[s->info_toggle];
    memset(buf, 0, sizeof(s->info_buf[0]));
    put16(buf, q->nbytes / 2 + 1);
    put16(buf + 2, q->type);
    memcpy(buf + 4, q->data, q->nbytes);
    s->regs[H_INFOFID / 2] = fid;
    wifi_event(s, EV_INFO);
}

static void link_status(RBWifiPCIState *s, uint16_t status)
{
    uint8_t b[2];

    put16(b, status);
    info_queue(s, 0xf200, b, 2);
}

static void scan_complete(RBWifiPCIState *s)
{
    uint8_t data[RB_WIFI_MAX_NETS * 50];
    int n = s->n_nets;

    memset(data, 0, sizeof(data));
    for (int i = 0; i < n; i++) {
        uint8_t *e = data + 50 * i;
        RBWifiNetwork *w = &s->nets[i];
        put16(e, w->channel);
        put16(e + 2, w->noise + 0x95);
        put16(e + 4, w->signal + 0x95);
        memcpy(e + 6, w->bssid, 6);
        put16(e + 12, 100);
        put16(e + 14, w->cap);
        put16(e + 16, w->ssid_len);
        memcpy(e + 18, w->ssid, w->ssid_len);
    }
    info_queue(s, 0xf101, data, 50 * n);
}

static bool network_parse(QDict *d, RBWifiNetwork *w)
{
    int n;

    memset(w, 0, sizeof(*w));
    n = hex_parse(qdict_get_try_str(d, "ssid"), w->ssid, sizeof(w->ssid));
    if (n < 0 || !mac_parse(qdict_get_try_str(d, "bssid"), w->bssid)) {
        return false;
    }
    w->ssid_len = n;
    w->channel = MIN(MAX(qdict_get_try_int(d, "channel", 1), 1), 14);
    w->signal = MIN(MAX(qdict_get_try_int(d, "signal", -60), -110), -10);
    w->noise = MIN(MAX(qdict_get_try_int(d, "noise", -95), -120), -10);
    w->cap = qdict_get_try_bool(d, "ibss", false) ? 0x0002 : 0x0001;
    if (qdict_get_try_bool(d, "privacy", false)) {
        w->cap |= 0x0010;
    }
    return true;
}

static void bridge_networks(RBWifiPCIState *s, QDict *d)
{
    QList *list = qobject_to(QList, qdict_get(d, "networks"));
    QListEntry *e;
    int n = 0;

    if (!list) {
        return;
    }
    QLIST_FOREACH_ENTRY(list, e) {
        QDict *nd = qobject_to(QDict, qlist_entry_obj(e));
        if (n < RB_WIFI_MAX_NETS && nd && network_parse(nd, &s->nets[n])) {
            n++;
        }
    }
    s->n_nets = n;
    if (s->scan_wait && qdict_haskey(d, "seq") &&
        qdict_get_try_int(d, "seq", -1) == s->scan_seq) {
        s->scan_wait = false;
        timer_del(s->scan_timer);
        if (s->scan_pending && s->port_enabled) {
            s->scan_pending = false;
            scan_complete(s);
        }
    }
}

static void bridge_link(RBWifiPCIState *s, QDict *d)
{
    const char *state = qdict_get_try_str(d, "state");
    bool was = s->linked;
    RBWifiNetwork w;

    if (!state) {
        return;
    }
    if (qdict_haskey(d, "seq") &&
        qdict_get_try_int(d, "seq", -1) != s->join_seq) {
        return;
    }
    if (!s->port_enabled || s->ibss) {
        return;
    }
    if (!strcmp(state, "associated") && network_parse(d, &w)) {
        bool changed = was && memcmp(s->cur_bssid, w.bssid, 6);
        bool back = !was && s->lost && !memcmp(s->cur_bssid, w.bssid, 6);
        memcpy(s->cur_ssid, w.ssid, w.ssid_len);
        s->cur_ssid_len = w.ssid_len;
        memcpy(s->cur_bssid, w.bssid, 6);
        s->cur_channel = w.channel;
        s->cur_signal = w.signal;
        s->cur_noise = w.noise;
        s->linked = true;
        s->lost = false;
        if (!was) {
            link_status(s, back ? 5 : 1);
        } else if (changed) {
            link_status(s, 3);
        }
    } else if (!strcmp(state, "lost")) {
        if (was) {
            s->linked = false;
            s->lost = true;
            link_status(s, 4);
        }
    } else if (!strcmp(state, "failed")) {
        s->linked = false;
        s->lost = false;
        link_status(s, was ? 2 : 6);
    } else if (was) {
        s->linked = false;
        s->lost = false;
        link_status(s, 2);
    }
}

static void bridge_message(RBWifiPCIState *s, const char *line)
{
    Error *err = NULL;
    QObject *obj = qobject_from_json(line, &err);
    QDict *d = qobject_to(QDict, obj);
    const char *type;

    if (!d) {
        error_free(err);
        qobject_unref(obj);
        return;
    }
    type = qdict_get_try_str(d, "type");
    if (!type) {
        /* ignore */
    } else if (!strcmp(type, "networks")) {
        bridge_networks(s, d);
    } else if (!strcmp(type, "link")) {
        bridge_link(s, d);
    }
    qobject_unref(obj);
}

static int bridge_can_read(void *opaque)
{
    return 4096;
}

static void bridge_read(void *opaque, const uint8_t *buf, int size)
{
    RBWifiPCIState *s = opaque;

    for (int i = 0; i < size; i++) {
        if (buf[i] != '\n') {
            if (s->rx_discard) {
                continue;
            }
            if (s->rxline->len >= AP_RX_LINE_MAX) {
                s->rx_discard = true;
                g_string_truncate(s->rxline, 0);
                continue;
            }
            g_string_append_c(s->rxline, buf[i]);
            continue;
        }
        if (!s->rx_discard && s->rxline->len) {
            bridge_message(s, s->rxline->str);
        }
        s->rx_discard = false;
        g_string_truncate(s->rxline, 0);
    }
}

static void bridge_grace_cb(void *opaque)
{
    RBWifiPCIState *s = opaque;

    if (s->bridge_open || s->bridge_away) {
        return;
    }
    s->bridge_away = true;
    s->n_nets = 0;
    if (s->port_enabled && !s->ibss && s->linked) {
        s->linked = false;
        s->lost = true;
        link_status(s, 4);
    }
}

static void bridge_event(void *opaque, QEMUChrEvent event)
{
    RBWifiPCIState *s = opaque;
    char mac[18];

    switch (event) {
    case CHR_EVENT_OPENED:
        timer_del(s->grace_timer);
        s->bridge_open = true;
        s->bridge_opens++;
        g_string_truncate(s->rxline, 0);
        g_string_truncate(s->txq, 0);
        s->rx_discard = false;
        snprintf(mac, sizeof(mac), "%02x:%02x:%02x:%02x:%02x:%02x", s->mac[0],
                 s->mac[1], s->mac[2], s->mac[3], s->mac[4], s->mac[5]);
        s->bridge_away = false;
        bridge_send(s, "{\"type\":\"hello\",\"version\":%d,\"mac\":\"%s\","
                    "\"firmware\":\"%u.%u\"}", AP_BRIDGE_VERSION, mac,
                    s->sta_major, s->sta_minor);
        bridge_send_state(s);
        if (s->port_enabled && !s->ibss) {
            bridge_send_join(s);
        }
        break;
    case CHR_EVENT_CLOSED:
        if (!s->bridge_open) {
            break;
        }
        s->bridge_open = false;
        g_string_truncate(s->txq, 0);
        g_string_truncate(s->rxline, 0);
        s->rx_discard = false;
        if (s->tx_watch) {
            g_source_remove(s->tx_watch);
            s->tx_watch = 0;
        }
        if (s->scan_wait) {
            s->scan_wait = false;
            timer_mod(s->scan_timer, qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL) +
                      s->scan_delay_ms);
        }
        timer_mod(s->grace_timer, qemu_clock_get_ms(QEMU_CLOCK_REALTIME) +
                  s->bridge_grace_ms);
        break;
    default:
        break;
    }
}

static void assoc_timer_cb(void *opaque)
{
    RBWifiPCIState *s = opaque;
    RBWifiRecord *own;

    if (!s->port_enabled || s->linked || !ibss_mode(s)) {
        return;
    }
    own = cfg_rec(s, 0xfc04);
    s->cur_ssid_len = (own && own->len >= 2) ? MIN(own->data[0], 32) : 0;
    if (s->cur_ssid_len) {
        memcpy(s->cur_ssid, own->data + 2, s->cur_ssid_len);
    }
    memcpy(s->cur_bssid, s->mac, 6);
    s->cur_bssid[0] |= 0x02;
    s->cur_channel = cfg_word(s, 0xfc03, 3);
    s->cur_signal = -50;
    s->cur_noise = -95;
    s->linked = true;
    s->ibss = true;
    link_status(s, 1);
}

/* Packet path (Hermes 802.3 descriptor <-> QEMU Ethernet netdev) */
#define HFS_DAT_LEN 0x2c
#define HFS_DA      0x2e
#define HFS_LEN     0x3a
#define HFS_DAT     0x3c
#define AP_ETH_MTU  1500

static const uint8_t snap_rfc1042[6] = { 0xaa, 0xaa, 0x03, 0x00, 0x00, 0x00 };
static const uint8_t snap_8021h[6] = { 0xaa, 0xaa, 0x03, 0x00, 0x00, 0xf8 };

static void tx_bh_cb(void *opaque)
{
    RBWifiPCIState *s = opaque;

    while (s->txf_count) {
        unsigned i = s->txf_head;
        s->txf_head = (s->txf_head + 1) % RB_WIFI_TXQ;
        s->txf_count--;
        qemu_send_packet(qemu_get_queue(s->nic), s->txf[i], s->txf_len[i]);
    }
}

static bool wifi_transmit(RBWifiPCIState *s, const uint8_t *f, unsigned flen)
{
    uint8_t *eth;
    unsigned len = (f[HFS_LEN] << 8) | f[HFS_LEN + 1];
    unsigned dlen = f[HFS_DAT_LEN] | (f[HFS_DAT_LEN + 1] << 8);
    unsigned n;

    if (len > 2312 || HFS_DAT + len > MAX_FID_BYTES) {
        len = dlen;
    }
    if (!s->port_enabled || !s->linked || s->ibss || len < 8 ||
        len > AP_ETH_MTU + 8 || HFS_DAT + len > MAX_FID_BYTES ||
        s->txf_count >= RB_WIFI_TXQ) {
        return false;
    }
    eth = s->txf[(s->txf_head + s->txf_count) % RB_WIFI_TXQ];
    memcpy(eth, f + HFS_DA, 12);
    if (!memcmp(f + HFS_DAT, snap_rfc1042, 6) ||
        !memcmp(f + HFS_DAT, snap_8021h, 6)) {
        memcpy(eth + 12, f + HFS_DAT + 6, len - 6);
        n = 12 + len - 6;
    } else {
        eth[12] = len >> 8;
        eth[13] = len;
        memcpy(eth + 14, f + HFS_DAT, len);
        n = 14 + len;
    }
    s->tx_frames++;
    s->txf_len[(s->txf_head + s->txf_count) % RB_WIFI_TXQ] = n;
    s->txf_count++;
    qemu_bh_schedule(s->tx_bh);
    return true;
}

static bool wifi_can_receive(NetClientState *nc)
{
    RBWifiPCIState *s = qemu_get_nic_opaque(nc);
    return !s->rx_pending;
}

static ssize_t wifi_receive(NetClientState *nc, const uint8_t *buf, size_t size)
{
    RBWifiPCIState *s = qemu_get_nic_opaque(nc);
    uint8_t *f = s->rx_buf;
    unsigned type, plen;
    uint16_t status = 0;

    if (size < 14 || !s->port_enabled || !s->linked || s->ibss) {
        return size;
    }
    if (!(buf[0] & 1) && memcmp(buf, s->mac, 6)) {
        return size;
    }
    if (s->rx_pending) {
        return 0;
    }
    memset(f, 0, HFS_DAT);
    type = (buf[12] << 8) | buf[13];
    if (type >= 0x0600) {
        bool tunnel = type == 0x80f3 || type == 0x8137;
        plen = 6 + 2 + size - 14;
        if (HFS_DAT + plen > sizeof(s->rx_buf)) {
            return size;
        }
        memcpy(f + HFS_DAT, tunnel ? snap_8021h : snap_rfc1042, 6);
        memcpy(f + HFS_DAT + 6, buf + 12, size - 12);
        status = tunnel ? 0x4000 : 0x2000;
    } else {
        plen = MIN(type, size - 14);
        if (HFS_DAT + plen > sizeof(s->rx_buf)) {
            return size;
        }
        memcpy(f + HFS_DAT, buf + 14, plen);
    }
    put16(f, status);
    f[0x08] = 0x95 + s->cur_noise;
    f[0x09] = 0x95 + s->cur_signal;
    f[0x0a] = 110;
    put16(f + 0x0e, s->ibss ? 0x0008 : 0x0208);
    memcpy(f + 0x12, buf, 6);
    memcpy(f + 0x18, s->ibss ? buf + 6 : s->cur_bssid, 6);
    memcpy(f + 0x1e, s->ibss ? s->cur_bssid : buf + 6, 6);
    put16(f + HFS_DAT_LEN, plen);
    memcpy(f + HFS_DA, buf, 12);
    f[HFS_LEN] = plen >> 8;
    f[HFS_LEN + 1] = plen;
    s->rx_frames++;
    s->rx_pending = true;
    timer_mod_ns(s->rx_timer, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) +
                 (int64_t)s->rx_delay_us * 1000);
    return size;
}

static void rx_timer_cb(void *opaque)
{
    RBWifiPCIState *s = opaque;

    if (s->rx_pending) {
        s->regs[H_RXFID / 2] = RX_FID;
        wifi_event(s, EV_RX);
    }
}

static NetClientInfo rb_wifi_pci_net_info = {
    .type = NET_CLIENT_DRIVER_NIC,
    .size = sizeof(NICState),
    .can_receive = wifi_can_receive,
    .receive = wifi_receive,
};

static void trigger_scan(RBWifiPCIState *s)
{
    s->scan_pending = true;
    if (s->bridge_open) {
        s->scan_seq = ++s->seq;
        s->scan_wait = true;
        bridge_send(s, "{\"type\":\"scan\",\"seq\":%u}", s->scan_seq);
        timer_mod(s->scan_timer, qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL) +
                  s->scan_timeout_ms);
    } else {
        timer_mod(s->scan_timer, qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL) +
                  s->scan_delay_ms);
    }
}

static void wifi_command(RBWifiPCIState *s, uint16_t cmd)
{
    uint16_t code = cmd & 0x3f;
    uint16_t p0 = s->regs[H_PARAM0 / 2];
    uint16_t p1 = s->regs[H_PARAM1 / 2];
    uint16_t p2 = s->regs[H_PARAM2 / 2];
    uint16_t result = 0;
    uint16_t r0 = 0, r1 = 0, r2 = 0;
    uint16_t extra_ev = 0;

    wifi_trace(s, "cmd=0x%04x p0=0x%04x p1=0x%04x p2=0x%04x",
               cmd, p0, p1, p2);
    switch (code) {
    case CMD_INIT:
        card_reset(s);
        bridge_send_state(s);
        if (s->download_pending) {
            s->sta_running = true;
            s->download_pending = false;
        }
        break;
    case CMD_ENABLE:
        s->port_enabled = true;
        s->linked = false;
        s->lost = false;
        s->cur_ssid_len = 0;
        s->ibss = ibss_mode(s);
        timer_del(s->assoc_timer);
        bridge_send_state(s);
        if (s->ibss) {
            timer_mod(s->assoc_timer, qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL) +
                      s->assoc_delay_ms);
        } else {
            bridge_send_join(s);
        }
        break;
    case CMD_DISABLE: {
        bool was = s->port_enabled;
        s->port_enabled = false;
        s->linked = false;
        s->lost = false;
        s->ibss = false;
        s->cur_ssid_len = 0;
        timer_del(s->assoc_timer);
        if (was) {
            bridge_send(s, "{\"type\":\"leave\"}");
            bridge_send_state(s);
        }
        break;
    }
    case CMD_DIAG:
        r0 = p0;
        r1 = ~p1;
        r2 = ~p2;
        break;
    case CMD_ALLOC: {
        int fid = fid_alloc(s);
        if (fid < 0 || p0 > MAX_FID_BYTES) {
            result = 0x7f;
        } else {
            s->regs[H_ALLOCFID / 2] = fid;
            extra_ev |= EV_ALLOC;
        }
        break;
    }
    case CMD_TX: {
        unsigned slot = (p0 - FID_BASE) / FID_STEP;
        if (p0 < FID_BASE || slot >= RB_WIFI_MAX_FIDS || !s->fid_used[slot]) {
            result = 0x7f;
        } else {
            extra_ev |= wifi_transmit(s, s->fid_data[slot], s->fid_len[slot]) ?
                        EV_TX : EV_TXEXC;
            if (cmd & 0x0100) {
                s->regs[H_TXCOMPLFID / 2] = p0;
            }
            if (s->reclaim_count < RB_WIFI_MAX_FIDS) {
                s->reclaim_q[s->reclaim_count++] = p0;
                timer_mod(s->alloc_timer,
                          qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL) + 1);
            }
        }
        break;
    }
    case CMD_NOTIFY:
        break;
    case CMD_INQUIRE:
        if (p0 == 0xf101 || p0 == 0xf104) {
            trigger_scan(s);
        } else if (p0 == 0xf200) {
            link_status(s, s->linked ? 1 : 2);
        } else if (p0 == 0xf100) {
            uint8_t tallies[64];
            memset(tallies, 0, sizeof(tallies));
            info_queue(s, 0xf100, tallies, sizeof(tallies));
        }
        break;
    case CMD_ACCESS:
        if (cmd & 0x0100) {
            RBWifiRecord *n = g_new(RBWifiRecord, 1);
            s->ridbuf.type = p0;
            *n = s->ridbuf;
            g_hash_table_replace(s->cfg, GUINT_TO_POINTER((guint)p0), n);
            if (p0 == 0xfce1 || p0 == 0xfce5) {
                trigger_scan(s);
            }
        } else {
            memset(&s->ridbuf, 0, sizeof(s->ridbuf));
            if (!rid_read(s, p0, &s->ridbuf)) {
                wifi_trace(s, "rid_read missing rid=0x%04x", p0);
                s->ridbuf.type = p0;
                s->ridbuf.len = 0;
            }
        }
        break;
    case CMD_DOWNLD: {
        int mode = (cmd >> 8) & 3;
        if (mode == 1 || mode == 2) {
            s->dl_bytes = 0;
        } else if (mode == 0 && (s->program_mode == 1 || s->program_mode == 2) &&
                   s->dl_bytes) {
            s->download_pending = true;
        }
        s->program_mode = mode;
        break;
    }
    case CMD_READMIF:
    case CMD_WRITEMIF:
    case CMD_TEST:
        break;
    default:
        result = 0x7f;
        break;
    }
    s->regs[H_STATUS / 2] = (result << 8) | code;
    s->regs[H_RESP0 / 2] = r0;
    s->regs[H_RESP1 / 2] = r1;
    s->regs[H_RESP2 / 2] = r2;
    s->regs[H_CMD / 2] = cmd & ~0x8000;
    wifi_event(s, EV_CMD | extra_ev);
}

static uint64_t hermes_reg_read(RBWifiPCIState *s, hwaddr addr, unsigned size)
{
    if (addr >= 0x40 || (addr & 1)) {
        return 0xffff;
    }
    switch (addr) {
    case H_DATA0:
    case H_DATA1:
        return bap_read(s, (addr - H_DATA0) / 2, size == 1 ? 1 : 2, 0);
    case H_CONTROL:
        return s->aux_enabled ? 0xc000 : 0x0000;
    case H_AUXDATA: {
        uint16_t v = ram_read16(s, s->aux_addr);
        s->aux_addr += 2;
        return v;
    }
    case H_EVSTAT: {
        int64_t now = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
        if (s->tick_ns && now - s->last_tick >= s->tick_ns) {
            s->last_tick = now;
            s->regs[H_EVSTAT / 2] |= EV_TICK;
            wifi_update_irq(s);
        }
        return s->regs[addr / 2];
    }
    default:
        return s->regs[addr / 2];
    }
}

static void hermes_reg_write(RBWifiPCIState *s, hwaddr addr, uint64_t v,
                             unsigned size)
{
    if (addr >= 0x40 || (addr & 1)) {
        return;
    }
    switch (addr) {
    case H_CMD:
        wifi_command(s, v);
        return;
    case H_EVACK:
        wifi_trace(s, "evack=0x%04x evstat=0x%04x", (unsigned)v,
                   s->regs[H_EVSTAT / 2]);
        s->regs[H_EVSTAT / 2] &= ~v;
        wifi_update_irq(s);
        if ((v & EV_RX) && s->rx_pending) {
            s->rx_pending = false;
            qemu_flush_queued_packets(qemu_get_queue(s->nic));
        }
        if ((v & EV_INFO) && s->info_count) {
            timer_mod(s->info_timer,
                      qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL) + 1);
        }
        return;
    case H_INTEN:
        wifi_trace(s, "inten=0x%04x evstat=0x%04x", (unsigned)v,
                   s->regs[H_EVSTAT / 2]);
        s->regs[addr / 2] = v;
        wifi_update_irq(s);
        return;
    case H_OFFSET0:
    case H_OFFSET1: {
        int n = (addr - H_OFFSET0) / 2;
        uint16_t sel = s->regs[(H_SELECT0 + 2 * n) / 2];
        unsigned osize;
        uint8_t *obj = bap_object(s, sel, &osize);
        uint16_t o = v & 0x0ffe;
        s->bap_off[n] = o;
        if ((sel < 0xfc00 && !obj) || o >= osize) {
            s->regs[addr / 2] = o | OFF_ERR;
        } else {
            s->regs[addr / 2] = o;
        }
        return;
    }
    case H_DATA0:
    case H_DATA1:
        bap_write(s, (addr - H_DATA0) / 2, v, size == 1 ? 1 : 2, 0);
        return;
    case H_CONTROL:
        if (v == 0x8000 && s->regs[H_PARAM0 / 2] == 0xfe01 &&
            s->regs[H_PARAM1 / 2] == 0xdc23 && s->regs[H_PARAM2 / 2] == 0xba45) {
            s->aux_enabled = true;
        } else if (v == 0x4000) {
            s->aux_enabled = false;
        }
        return;
    case H_AUXPAGE:
    case H_AUXOFFSET:
        s->regs[addr / 2] = v;
        s->aux_addr = ((uint32_t)s->regs[H_AUXPAGE / 2] << 7) +
                      (s->regs[H_AUXOFFSET / 2] & 0x7f);
        return;
    case H_AUXDATA:
        ram_write16(s, s->aux_addr, v);
        if (s->program_mode == 1 || s->program_mode == 2) {
            s->dl_bytes += 2;
        }
        s->aux_addr += 2;
        return;
    case H_STATUS:
    case H_RESP0:
    case H_RESP1:
    case H_RESP2:
        return;
    default:
        s->regs[addr / 2] = v;
        return;
    }
}

static uint32_t bridge_reg_read(RBWifiPCIState *s, hwaddr reg)
{
    switch (reg) {
    case LB_SLOTCTL:
        return s->bridge_slotctl;
    case LB_CARDCTL:
        return s->bridge_cardctl;
    case LB_INTEN:
        return s->bridge_inten;
    case LB_GPIO:
        return s->bridge_ctrl;
    case LB_ATTR_ADDR:
        return s->attr_addr;
    case LB_ATTR_DATA:
        return s->attr_mem[(s->attr_addr >> 1) & (sizeof(s->attr_mem) - 1)];
    default:
        return 0;
    }
}

static void bridge_reg_write(RBWifiPCIState *s, hwaddr reg, uint32_t v)
{
    switch (reg) {
    case LB_SLOTCTL:
        s->bridge_slotctl = v;
        break;
    case LB_CARDCTL:
        s->bridge_cardctl = v;
        break;
    case LB_INTEN:
        s->bridge_inten = v;
        wifi_update_irq(s);
        break;
    case LB_GPIO:
        s->bridge_ctrl = v;
        break;
    case LB_ATTR_ADDR:
        s->attr_addr = v;
        break;
    case LB_ATTR_DATA:
        s->attr_mem[(s->attr_addr >> 1) & (sizeof(s->attr_mem) - 1)] =
            (uint8_t)v;
        break;
    default:
        break;
    }
}

static uint64_t wifi_io_read(void *opaque, hwaddr addr, unsigned size)
{
    RBWifiPCIState *s = opaque;
    hwaddr haddr;
    hwaddr reg;

    if (s->is_prism25) {
        if ((addr & ~3ull) == P2_PCICOR) {
            return s->pcicor;
        }
        if ((addr & ~3ull) == P2_PCIHCR) {
            return s->pcihcr;
        }
        if (addr >= 0x80) {
            return 0;
        }
        haddr = addr >> 1;
    } else if (addr >= 0x40) {
        if (addr >= 0x80) {
            return 0;
        }
        haddr = addr - 0x40;
    } else if (size == 4 || s->bridge_mode) {
        uint32_t v;
        if (!s->bridge_mode) {
            s->bridge_mode = true;
            wifi_update_irq(s);
            wifi_trace(s, "bridge mode activated by read at 0x%02x size=%u",
                       (unsigned)addr, size);
        }
        v = bridge_reg_read(s, addr & ~3ull);
        v >>= (addr & 3u) * 8u;
        if (size == 1) {
            v &= 0xffu;
        } else if (size == 2) {
            v &= 0xffffu;
        }
        wifi_trace(s, "bridge rd [0x%02x/%u] -> 0x%08x",
                   (unsigned)addr, size, v);
        return v;
    } else {
        haddr = addr;
    }

    reg = haddr & ~1ull;
    if (size == 1 && (reg == H_DATA0 || reg == H_DATA1)) {
        return bap_read(s, (reg - H_DATA0) / 2, 1, haddr & 1u);
    }
    if (size == 1 && haddr < 0x40) {
        uint64_t v = hermes_reg_read(s, reg, 2);
        return (haddr & 1) ? (v >> 8) & 0xff : v & 0xff;
    }
    if (size == 4 && haddr + 2 < 0x40) {
        uint64_t lo = hermes_reg_read(s, reg, 2);
        uint64_t hi = hermes_reg_read(s, reg + 2, 2);
        return lo | (hi << 16);
    }
    return hermes_reg_read(s, haddr, size == 4 ? 2 : size);
}

static void wifi_io_write(void *opaque, hwaddr addr, uint64_t v, unsigned size)
{
    RBWifiPCIState *s = opaque;
    hwaddr haddr;
    hwaddr reg;

    if (s->is_prism25) {
        if ((addr & ~3ull) == P2_PCICOR) {
            s->pcicor = v & 0xffff;
            if (v & 0x0080) {
                card_reset(s);
            }
            return;
        }
        if ((addr & ~3ull) == P2_PCIHCR) {
            s->pcihcr = v & 0xffff;
            return;
        }
        if (addr >= 0x80) {
            return;
        }
        haddr = addr >> 1;
    } else if (addr >= 0x40) {
        if (addr >= 0x80) {
            return;
        }
        haddr = addr - 0x40;
    } else if (size == 4 || s->bridge_mode) {
        hwaddr breg = addr & ~3ull;
        uint32_t cur;
        if (!s->bridge_mode) {
            s->bridge_mode = true;
            wifi_update_irq(s);
            wifi_trace(s, "bridge mode activated by write at 0x%02x size=%u",
                       (unsigned)addr, size);
        }
        if (size == 4) {
            cur = (uint32_t)v;
        } else {
            uint32_t mask = (size == 1 ? 0xffu : 0xffffu) << ((addr & 3u) * 8u);
            cur = bridge_reg_read(s, breg);
            cur = (cur & ~mask) | (((uint32_t)v << ((addr & 3u) * 8u)) & mask);
        }
        wifi_trace(s, "bridge wr [0x%02x/%u] <- 0x%08x",
                   (unsigned)addr, size, cur);
        bridge_reg_write(s, breg, cur);
        return;
    } else {
        haddr = addr;
    }

    reg = haddr & ~1ull;
    if (size == 1 && (reg == H_DATA0 || reg == H_DATA1)) {
        bap_write(s, (reg - H_DATA0) / 2, v & 0xff, 1, haddr & 1u);
    } else if (size == 1 && haddr < 0x40) {
        hermes_reg_write(s, reg, (haddr & 1) ? (v & 0xff) << 8 : v & 0xff, 2);
    } else if (size == 4 && haddr + 2 < 0x40) {
        hermes_reg_write(s, reg, v & 0xffffu, 2);
        hermes_reg_write(s, reg + 2, (v >> 16) & 0xffffu, 2);
    } else {
        hermes_reg_write(s, haddr, v, size == 4 ? 2 : size);
    }
}

static const MemoryRegionOps wifi_bar_ops = {
    .read = wifi_io_read,
    .write = wifi_io_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 4 },
    .impl = { .min_access_size = 1, .max_access_size = 4 },
};

static void alloc_timer_cb(void *opaque)
{
    RBWifiPCIState *s = opaque;

    if (!s->reclaim_count) {
        return;
    }
    if (s->regs[H_EVSTAT / 2] & EV_ALLOC) {
        timer_mod(s->alloc_timer, qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL) + 1);
        return;
    }
    s->regs[H_ALLOCFID / 2] = s->reclaim_q[0];
    memmove(s->reclaim_q, s->reclaim_q + 1,
            --s->reclaim_count * sizeof(s->reclaim_q[0]));
    wifi_event(s, EV_ALLOC);
    if (s->reclaim_count) {
        timer_mod(s->alloc_timer, qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL) + 1);
    }
}

static void scan_timer_cb(void *opaque)
{
    RBWifiPCIState *s = opaque;

    s->scan_wait = false;
    if (s->scan_pending && s->port_enabled) {
        s->scan_pending = false;
        scan_complete(s);
    }
}

static char *wifi_status_get(Object *obj, Error **errp)
{
    RBWifiPCIState *s = RB_WIFI_PCI(obj);
    PCIDevice *pd = PCI_DEVICE(s);

    return g_strdup_printf(
        "model=%s pci=%04x:%04x bridge=%d linked=%d nets=%d tx=%u rx=%u",
        s->is_prism25 ? "prism25" : "orinoco",
        pci_get_word(pd->config + PCI_VENDOR_ID),
        pci_get_word(pd->config + PCI_DEVICE_ID),
        s->bridge_open, s->linked, s->n_nets, s->tx_frames, s->rx_frames);
}

static void rb_wifi_pci_init_vpd_and_cis(RBWifiPCIState *s)
{
    static const char id_str[] = "ORiNOCO PCI Adapter";
    static const char sn_str[22] = "RBWT000000000000000001";
    static const uint8_t v0_data[12] = {
        0x01, 0x00, 0x00, 0x00, 0x09, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    };
    static const uint8_t v1_data[14] = {
        0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x28, 0x00,
        0x00, 0x00, 0x01, 0x00, 0x01, 0x00
    };
    static const uint8_t cis_hdr[] = {
        0x20, 0x04, 0x56, 0x01, 0x02, 0x00, /* CISTPL_MANFID: Lucent 0x0156:0x0002 */
        0xff                                 /* CISTPL_END */
    };
    size_t pos = 0;
    size_t id_len = sizeof(id_str) - 1;
    size_t vr_len = (3 + sizeof(v0_data)) + (3 + sizeof(v1_data)) +
                    (3 + sizeof(sn_str));

    memset(s->vpd, 0, sizeof(s->vpd));
    s->vpd[pos++] = 0x82;
    s->vpd[pos++] = (uint8_t)id_len;
    s->vpd[pos++] = (uint8_t)(id_len >> 8);
    memcpy(s->vpd + pos, id_str, id_len);
    pos += id_len;

    s->vpd[pos++] = 0x90;
    s->vpd[pos++] = (uint8_t)vr_len;
    s->vpd[pos++] = (uint8_t)(vr_len >> 8);

    s->vpd[pos++] = 'V';
    s->vpd[pos++] = '0';
    s->vpd[pos++] = sizeof(v0_data);
    memcpy(s->vpd + pos, v0_data, sizeof(v0_data));
    pos += sizeof(v0_data);

    s->vpd[pos++] = 'V';
    s->vpd[pos++] = '1';
    s->vpd[pos++] = sizeof(v1_data);
    memcpy(s->vpd + pos, v1_data, sizeof(v1_data));
    pos += sizeof(v1_data);

    s->vpd[pos++] = 'S';
    s->vpd[pos++] = 'N';
    s->vpd[pos++] = sizeof(sn_str);
    memcpy(s->vpd + pos, sn_str, sizeof(sn_str));
    pos += sizeof(sn_str);

    s->vpd[pos++] = 0x78;
    s->vpd[pos++] = 0x00;

    memset(s->attr_mem, 0, sizeof(s->attr_mem));
    memcpy(s->attr_mem, cis_hdr, sizeof(cis_hdr));
}

static void rb_wifi_pci_config_write(PCIDevice *dev, uint32_t addr,
                                     uint32_t val, int len)
{
    RBWifiPCIState *s = RB_WIFI_PCI(dev);

    pci_default_write_config(dev, addr, val, len);
    if (!s->is_prism25 &&
        ranges_overlap(addr, len, RB_VPD_CAP_OFF + 2, 2)) {
        uint16_t vpd_ctl = pci_get_word(dev->config + RB_VPD_CAP_OFF + 2);
        if (!(vpd_ctl & 0x8000u)) {
            uint16_t voff = vpd_ctl & 0x7fffu;
            uint32_t dword = 0;
            for (int i = 0; i < 4; i++) {
                if ((size_t)voff + i < sizeof(s->vpd)) {
                    dword |= (uint32_t)s->vpd[voff + i] << (8 * i);
                }
            }
            pci_set_long(dev->config + RB_VPD_CAP_OFF + 4, dword);
            pci_set_word(dev->config + RB_VPD_CAP_OFF + 2, vpd_ctl | 0x8000u);
            wifi_trace(s, "vpd read off=0x%04x -> 0x%08x", voff, dword);
        }
    }
}

static void rb_wifi_pci_realize(PCIDevice *dev, Error **errp)
{
    RBWifiPCIState *s = RB_WIFI_PCI(dev);
    static const uint8_t def_mac[6] = { 0x02, 0x52, 0x42, 0x57, 0x00, 0x01 };
    static const uint8_t zero[6];

    if (s->model && !strcmp(s->model, "prism25")) {
        s->is_prism25 = true;
    } else if (!s->model || !strcmp(s->model, "orinoco")) {
        s->is_prism25 = false;
    } else {
        error_setg(errp, "rb-wifi-pci: unknown model '%s' (use orinoco or prism25)",
                   s->model);
        return;
    }

    if (s->is_prism25) {
        pci_config_set_vendor_id(dev->config, 0x1260);
        pci_config_set_device_id(dev->config, 0x3873);
        pci_config_set_revision(dev->config, 0x01);
        pci_set_word(dev->config + PCI_SUBSYSTEM_VENDOR_ID, 0x1186);
        pci_set_word(dev->config + PCI_SUBSYSTEM_ID, 0x3700);
        s->nic_id = 0x8013;
        s->pri_major = 1;
        s->pri_minor = 1;
        s->sta_comp = 0x1f;
        s->sta_major = 1;
        s->sta_minor = 7;
    } else {
        pci_config_set_vendor_id(dev->config, 0x11c1);
        pci_config_set_device_id(dev->config, 0xab20);
        pci_config_set_revision(dev->config, 0x01);
        pci_set_word(dev->config + PCI_SUBSYSTEM_VENDOR_ID, 0x11c1);
        pci_set_word(dev->config + PCI_SUBSYSTEM_ID, 0xab20);
        s->nic_id = 0x0003;
        s->pri_major = 4;
        s->pri_minor = 4;
        s->sta_comp = 0x1f;
        s->sta_major = 8;
        s->sta_minor = 72;
    }
    pci_config_set_class(dev->config, PCI_CLASS_NETWORK_OTHER);
    dev->config[PCI_INTERRUPT_PIN] = 1;

    if (!memcmp(s->conf.macaddr.a, zero, 6)) {
        memcpy(s->conf.macaddr.a, def_mac, 6);
    }
    memcpy(s->mac, s->conf.macaddr.a, 6);
    s->nic = qemu_new_nic(&rb_wifi_pci_net_info, &s->conf,
                          object_get_typename(OBJECT(dev)),
                          DEVICE(dev)->id,
                          &DEVICE(dev)->mem_reentrancy_guard, s);
    qemu_format_nic_info_str(qemu_get_queue(s->nic), s->mac);

    if (s->is_prism25) {
        memory_region_init_io(&s->bar0, OBJECT(s), &wifi_bar_ops, s,
                              "rb-wifi-pci-mmio", 0x1000);
        pci_register_bar(dev, 0, PCI_BASE_ADDRESS_SPACE_MEMORY, &s->bar0);
    } else {
        int cap;
        memory_region_init_io(&s->bar0, OBJECT(s), &wifi_bar_ops, s,
                              "rb-wifi-pci-io", 0x80);
        pci_register_bar(dev, 0, PCI_BASE_ADDRESS_SPACE_IO, &s->bar0);
        cap = pci_add_capability(dev, PCI_CAP_ID_PM, RB_PM_CAP_OFF,
                                 PCI_PM_SIZEOF, errp);
        if (cap < 0) {
            return;
        }
        pci_set_word(dev->config + RB_PM_CAP_OFF + PCI_PM_PMC, 0x0001);
        cap = pci_add_capability(dev, PCI_CAP_ID_VPD, RB_VPD_CAP_OFF, 8, errp);
        if (cap < 0) {
            return;
        }
        dev->wmask[RB_VPD_CAP_OFF + 2] = 0xff;
        dev->wmask[RB_VPD_CAP_OFF + 3] = 0xff;
        rb_wifi_pci_init_vpd_and_cis(s);
    }

    s->ram = g_hash_table_new_full(g_direct_hash, g_direct_equal, NULL, g_free);
    s->cfg = g_hash_table_new_full(g_direct_hash, g_direct_equal, NULL, g_free);
    s->sta_running = true;
    s->tick_ns = (int64_t)s->tick_us * 1000;

    s->info_timer = timer_new_ms(QEMU_CLOCK_VIRTUAL, info_deliver, s);
    s->scan_timer = timer_new_ms(QEMU_CLOCK_VIRTUAL, scan_timer_cb, s);
    s->assoc_timer = timer_new_ms(QEMU_CLOCK_VIRTUAL, assoc_timer_cb, s);
    s->alloc_timer = timer_new_ms(QEMU_CLOCK_VIRTUAL, alloc_timer_cb, s);
    s->rx_timer = timer_new_ns(QEMU_CLOCK_VIRTUAL, rx_timer_cb, s);
    s->grace_timer = timer_new_ms(QEMU_CLOCK_REALTIME, bridge_grace_cb, s);
    s->tx_bh = qemu_bh_new_guarded(tx_bh_cb, s,
                                   &DEVICE(dev)->mem_reentrancy_guard);
    s->rxline = g_string_new(NULL);
    s->txq = g_string_new(NULL);
    if (qemu_chr_fe_backend_connected(&s->chr)) {
        qemu_chr_fe_set_handlers(&s->chr, bridge_can_read, bridge_read,
                                 bridge_event, NULL, s, NULL, true);
    }
}

static void rb_wifi_pci_exit(PCIDevice *dev)
{
    RBWifiPCIState *s = RB_WIFI_PCI(dev);

    qemu_chr_fe_deinit(&s->chr, false);
    if (s->tx_watch) {
        g_source_remove(s->tx_watch);
        s->tx_watch = 0;
    }
    if (s->info_timer) {
        timer_free(s->info_timer);
        timer_free(s->scan_timer);
        timer_free(s->assoc_timer);
        timer_free(s->alloc_timer);
        timer_free(s->rx_timer);
        timer_free(s->grace_timer);
    }
    if (s->tx_bh) {
        qemu_bh_delete(s->tx_bh);
    }
    if (s->ram) {
        g_hash_table_destroy(s->ram);
    }
    if (s->cfg) {
        g_hash_table_destroy(s->cfg);
    }
    if (s->rxline) {
        g_string_free(s->rxline, true);
    }
    if (s->txq) {
        g_string_free(s->txq, true);
    }
    if (s->nic) {
        qemu_del_nic(s->nic);
    }
}

static void rb_wifi_pci_reset(DeviceState *dev)
{
    RBWifiPCIState *s = RB_WIFI_PCI(dev);

    s->bridge_mode = false;
    s->bridge_ctrl = 0;
    s->bridge_inten = 0;
    s->bridge_cardctl = 0;
    s->bridge_slotctl = 0;
    s->attr_addr = 0;
    if (!s->is_prism25) {
        rb_wifi_pci_init_vpd_and_cis(s);
    }
    card_reset(s);
    s->pcicor = 0;
    s->pcihcr = 0;
}

static const VMStateDescription vmstate_rb_wifi_pci = {
    .name = "rb-wifi-pci",
    .unmigratable = 1,
};

static const Property rb_wifi_pci_properties[] = {
    DEFINE_NIC_PROPERTIES(RBWifiPCIState, conf),
    DEFINE_PROP_CHR("chardev", RBWifiPCIState, chr),
    DEFINE_PROP_STRING("model", RBWifiPCIState, model),
    DEFINE_PROP_BOOL("trace", RBWifiPCIState, trace, false),
    DEFINE_PROP_BOOL("trace-data", RBWifiPCIState, trace_data, false),
    DEFINE_PROP_UINT32("trace-limit", RBWifiPCIState, trace_limit, 200000),
    DEFINE_PROP_UINT32("tick-us", RBWifiPCIState, tick_us, 1024),
    DEFINE_PROP_UINT32("scan-delay-ms", RBWifiPCIState, scan_delay_ms, 300),
    DEFINE_PROP_UINT32("scan-timeout-ms", RBWifiPCIState, scan_timeout_ms, 3000),
    DEFINE_PROP_UINT32("assoc-delay-ms", RBWifiPCIState, assoc_delay_ms, 800),
    DEFINE_PROP_UINT32("bridge-grace-ms", RBWifiPCIState, bridge_grace_ms, 10000),
    DEFINE_PROP_UINT32("rx-delay-us", RBWifiPCIState, rx_delay_us, 0),
};

static void rb_wifi_pci_class_init(ObjectClass *klass, const void *data)
{
    DeviceClass *dc = DEVICE_CLASS(klass);
    PCIDeviceClass *k = PCI_DEVICE_CLASS(klass);

    k->realize = rb_wifi_pci_realize;
    k->exit = rb_wifi_pci_exit;
    k->config_write = rb_wifi_pci_config_write;
    device_class_set_legacy_reset(dc, rb_wifi_pci_reset);
    device_class_set_props(dc, rb_wifi_pci_properties);
    dc->vmsd = &vmstate_rb_wifi_pci;
    dc->desc = "RetroBoot x86 Wi-Fi PCI (ORiNOCO 11c1:ab20 / Prism 2.5 1260:3873)";
    set_bit(DEVICE_CATEGORY_NETWORK, dc->categories);
    object_class_property_add_str(klass, "wifi-status", wifi_status_get, NULL);
}

static const TypeInfo rb_wifi_pci_info = {
    .name = TYPE_RB_WIFI_PCI,
    .parent = TYPE_PCI_DEVICE,
    .instance_size = sizeof(RBWifiPCIState),
    .class_init = rb_wifi_pci_class_init,
    .interfaces = (const InterfaceInfo[]) {
        { INTERFACE_CONVENTIONAL_PCI_DEVICE },
        { },
    },
};

static void rb_wifi_pci_register_types(void)
{
    type_register_static(&rb_wifi_pci_info);
}

type_init(rb_wifi_pci_register_types)
