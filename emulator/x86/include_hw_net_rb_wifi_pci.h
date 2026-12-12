/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * RetroBoot x86 Wi-Fi PCI card (rb-wifi-pci).
 * Default model=orinoco: Lucent/Agere ORiNOCO PCI Adapter (11C1:AB20, 128-byte
 * PCI I/O BAR0 with Lucent PCI-to-PCMCIA bridge at 0x00..0x3F + Hermes-I at
 * 0x40..0x7F and PCI PM/VPD capabilities, plus direct 16-bit Hermes-I
 * fallback at 0x00..0x3F for legacy DOS/Win3.11 drivers).
 * Optional model=prism25: Intersil Prism 2.5 PCI (1260:3873, subsys 1186:3700,
 * 4 KiB PCI MMIO BAR0 with 32-bit register spacing and PCICOR at 0x4C).
 *
 * Copyright (c) 2026 RetroBoot contributors
 */
#ifndef HW_NET_RB_WIFI_PCI_H
#define HW_NET_RB_WIFI_PCI_H

#include "hw/pci/pci_device.h"
#include "net/net.h"
#include "chardev/char-fe.h"
#include "qemu/timer.h"
#include "qom/object.h"

#define TYPE_RB_WIFI_PCI "rb-wifi-pci"
OBJECT_DECLARE_SIMPLE_TYPE(RBWifiPCIState, RB_WIFI_PCI)

#define RB_WIFI_MAX_FIDS    16
#define RB_WIFI_MAX_NETS    32
#define RB_WIFI_INFO_QUEUE  16
#define RB_WIFI_TXQ         16

typedef struct RBWifiRecord {
    uint16_t len;
    uint16_t type;
    uint8_t data[256];
} RBWifiRecord;

typedef struct RBWifiNetwork {
    uint8_t ssid[32];
    uint8_t ssid_len;
    uint8_t bssid[6];
    uint16_t channel;
    uint16_t cap;
    int signal;
    int noise;
} RBWifiNetwork;

typedef struct RBWifiInfo {
    uint16_t type;
    uint16_t nbytes;
    uint8_t data[RB_WIFI_MAX_NETS * 64 + 8];
} RBWifiInfo;

typedef struct RBWifiPCIState {
    PCIDevice parent_obj;

    MemoryRegion bar0;
    NICState *nic;
    NICConf conf;
    CharFrontend chr;

    char *model;
    bool is_prism25;

    bool trace;
    bool trace_data;
    uint32_t trace_limit;
    uint32_t trace_count;

    uint16_t nic_id;
    uint16_t pri_major;
    uint16_t pri_minor;
    uint16_t sta_major;
    uint16_t sta_minor;
    uint16_t sta_comp;
    uint32_t tick_us;
    uint32_t scan_delay_ms;
    uint32_t scan_timeout_ms;
    uint32_t assoc_delay_ms;
    uint32_t bridge_grace_ms;
    uint32_t rx_delay_us;

    uint8_t mac[6];
    uint16_t regs[32];
    uint16_t pcicor;
    uint16_t pcihcr;
    uint16_t bap_off[2];
    bool irq_level;

    bool aux_enabled;
    uint32_t aux_addr;
    int program_mode;
    uint32_t dl_bytes;
    bool download_pending;
    bool sta_running;

    GHashTable *ram;
    GHashTable *cfg;
    RBWifiRecord ridbuf;

    bool fid_used[RB_WIFI_MAX_FIDS];
    uint8_t fid_data[RB_WIFI_MAX_FIDS][2560];
    uint16_t fid_len[RB_WIFI_MAX_FIDS];
    int fid_next;
    uint16_t reclaim_q[RB_WIFI_MAX_FIDS];
    int reclaim_count;
    QEMUTimer *alloc_timer;

    uint8_t info_buf[2][2048];
    int info_toggle;
    RBWifiInfo info_q[RB_WIFI_INFO_QUEUE];
    int info_head;
    int info_count;
    QEMUTimer *info_timer;

    uint8_t rx_buf[2560];
    bool rx_pending;
    QEMUTimer *rx_timer;
    uint8_t txf[RB_WIFI_TXQ][1600];
    uint16_t txf_len[RB_WIFI_TXQ];
    unsigned txf_head;
    unsigned txf_count;
    QEMUBH *tx_bh;

    bool port_enabled;
    bool linked;
    bool lost;
    bool ibss;
    uint8_t cur_ssid[32];
    uint8_t cur_ssid_len;
    uint8_t cur_bssid[6];
    uint16_t cur_channel;
    int cur_signal;
    int cur_noise;

    RBWifiNetwork nets[RB_WIFI_MAX_NETS];
    int n_nets;
    bool scan_pending;
    bool scan_wait;
    uint32_t scan_seq;
    uint32_t join_seq;
    uint32_t seq;
    QEMUTimer *scan_timer;
    QEMUTimer *assoc_timer;

    bool bridge_open;
    bool bridge_away;
    GString *rxline;
    GString *txq;
    bool rx_discard;
    guint tx_watch;
    QEMUTimer *grace_timer;

    int64_t last_tick;
    int64_t tick_ns;
    uint32_t tx_frames;
    uint32_t rx_frames;
    uint32_t bridge_opens;

    bool bridge_mode;
    uint32_t bridge_ctrl;
    uint32_t bridge_inten;
    uint32_t bridge_cardctl;
    uint32_t bridge_slotctl;
    uint32_t attr_addr;
    uint8_t attr_mem[1024];
    uint8_t vpd[256];
} RBWifiPCIState;

#endif /* HW_NET_RB_WIFI_PCI_H */
