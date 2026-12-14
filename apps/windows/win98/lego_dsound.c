/* Small DirectSound 1 buffer subset for the three legacy Win98 game folders.
 * One WinMM stream per DirectSound device. Only the mixer thread submits
 * prepared headers. CALLBACK_EVENT avoids entering game code from a driver. */
#ifndef RB_DSOUND_TEST
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <mmsystem.h>
#endif
#include <stdlib.h>
#include <string.h>

#ifndef DS_OK
#define DS_OK 0
#endif
#define DSERR_INVALIDPARAM 0x80070057L
#define DSERR_NOINTERFACE  0x80004002L
#define DSERR_NODRIVER     0x88780078L
#define DSERR_BADFORMAT    0x88780064L
#define DSERR_OUTOFMEMORY  0x8007000EL
#define DSBSTATUS_PLAYING  0x00000001
#define DSBSTATUS_LOOPING  0x00000004

typedef struct {
    DWORD dwSize;
    DWORD dwFlags;
    DWORD dwBufferBytes;
    DWORD dwReserved;
    LPWAVEFORMATEX lpwfxFormat;
} DSBUFFERDESC_MIN;

typedef struct {
    DWORD dwSize;
    DWORD dwFlags;
    DWORD dwBufferBytes;
    DWORD dwUnlockTransferRate;
    DWORD dwPlayCpuOverhead;
} DSBCAPS_MIN;

typedef struct {
    DWORD dwSize;
    DWORD dwFlags;
    DWORD dwMinSecondarySampleRate;
    DWORD dwMaxSecondarySampleRate;
    DWORD dwPrimaryBuffers;
    DWORD dwMaxHwMixingAllBuffers;
    DWORD dwMaxHwMixingStaticBuffers;
    DWORD dwMaxHwMixingStreamingBuffers;
    DWORD dwFreeHwMixingAllBuffers;
    DWORD dwFreeHwMixingStaticBuffers;
    DWORD dwFreeHwMixingStreamingBuffers;
    DWORD dwMaxHw3DAllBuffers;
    DWORD dwMaxHw3DStaticBuffers;
    DWORD dwMaxHw3DStreamingBuffers;
    DWORD dwFreeHw3DAllBuffers;
    DWORD dwFreeHw3DStaticBuffers;
    DWORD dwFreeHw3DStreamingBuffers;
    DWORD dwTotalHwMemBytes;
    DWORD dwFreeHwMemBytes;
    DWORD dwMaxContigFreeHwMemBytes;
    DWORD dwUnlockTransferRateHwBuffers;
    DWORD dwPlayCpuOverheadHwBuffers;
    DWORD dwReserved1;
    DWORD dwReserved2;
} DSCAPS_MIN;

/* Windows 98 AudioPCI programs two 1,376-frame DMA halves at 22,050 Hz.
 * Keep one more period ready while the driver returns a batch of headers.
 * Four equal headers per period keep playback cursor updates granular. */
enum { FRAMES = 344, BLOCKS = 12, MIX_RATE = 22050 };
typedef struct MyDS MyDS;
typedef struct MyDSBuffer {
    void **vtbl;
    LONG ref;
    MyDS *device;
    struct MyDSBuffer *next;
    DWORD flags;
    DWORD size;
    /* Lock returns staging storage. Unlock publishes only the ranges the
     * game wrote, without holding a mutex across arbitrary game code. */
    BYTE *data, *pcm;
    WAVEFORMATEX wfx;
    DWORD status;
    DWORD play_pos, mix_pos, phase;
    DWORD ends[BLOCKS]; /* next byte + 1 per submitted block, zero if absent */
    LONG volume, pan;
    int left, right;
    DWORD freq;
} MyDSBuffer;

struct MyDS {
    void **vtbl;
    LONG ref;
    DWORD speaker;
    CRITICAL_SECTION lock;
    MyDSBuffer *buffers;
    HMODULE winmm;
    HWAVEOUT wave;
    HANDLE wake, thread;
    LONG quit;
    int failed, prepared, head, queued;
    WAVEHDR headers[BLOCKS];
    short output[BLOCKS][FRAMES * 2];
    __typeof__(&waveOutOpen) open;
    __typeof__(&waveOutPrepareHeader) prepare;
    __typeof__(&waveOutWrite) write;
    __typeof__(&waveOutReset) reset;
    __typeof__(&waveOutUnprepareHeader) unprepare;
    __typeof__(&waveOutClose) close;
};

static ULONG STDMETHODCALLTYPE DS_Release(MyDS *d);

static int pcm_format(WAVEFORMATEX *out, const WAVEFORMATEX *in) {
    if (!in || in->wFormatTag != WAVE_FORMAT_PCM ||
        (in->nChannels != 1 && in->nChannels != 2) ||
        (in->wBitsPerSample != 8 && in->wBitsPerSample != 16) ||
        !in->nSamplesPerSec || in->nSamplesPerSec > 100000) return 0;
    /* Some old games pass the 16-byte PCMWAVEFORMAT without cbSize. */
    out->wFormatTag = WAVE_FORMAT_PCM;
    out->nChannels = in->nChannels;
    out->nSamplesPerSec = in->nSamplesPerSec;
    out->wBitsPerSample = in->wBitsPerSample;
    out->nBlockAlign = in->nChannels * (in->wBitsPerSample / 8);
    out->nAvgBytesPerSec = in->nSamplesPerSec * out->nBlockAlign;
    out->cbSize = 0;
    return 1;
}

static void seek_buffer(MyDSBuffer *b, DWORD pos) {
    pos %= b->size;
    b->play_pos = b->mix_pos = pos - pos % b->wfx.nBlockAlign;
    b->phase = 0;
    memset(b->ends, 0, sizeof b->ends);
}

static int gain(LONG db) {
    /* DirectSound volume and pan use hundredths of a decibel. */
    if (db <= -10000) return 0;
    double factor = 0.9988493699365052;  /* 10^(-1/2000) */
    double value = 32768.0;
    for (LONG n = -db; n; n >>= 1) {
        if (n & 1) value *= factor;
        factor *= factor;
    }
    return (int)(value + 0.5);
}

static void update_gain(MyDSBuffer *b) {
    b->left = gain(b->volume - (b->pan > 0 ? b->pan : 0));
    b->right = gain(b->volume + (b->pan < 0 ? b->pan : 0));
}

static int sample(const BYTE *p, int width) {
    return width == 1 ? (p[0] - 128) * 256 : (short)(p[0] | (p[1] << 8));
}

static int mix_block(MyDS *d, int slot) {
    int mix[FRAMES * 2] = {0};
    int active = 0;
    for (MyDSBuffer *b = d->buffers; b; b = b->next) {
        if (!(b->status & DSBSTATUS_PLAYING) || b->mix_pos >= b->size) continue;
        active = 1;
        const int width = b->wfx.wBitsPerSample / 8;
        const int offset = b->wfx.nChannels == 2 ? width : 0;
        for (int i = 0; i < FRAMES; ++i) {
            const BYTE *p = b->pcm + b->mix_pos;
            mix[2*i] += sample(p, width) * b->left / 32768;
            mix[2*i+1] += sample(p + offset, width) * b->right / 32768;
            /* Integer rate conversion, carrying the fractional sample across
             * both source ring wraps and output block boundaries. */
            b->phase += b->freq;
            b->mix_pos += (b->phase / MIX_RATE) * b->wfx.nBlockAlign;
            b->phase %= MIX_RATE;
            if (b->mix_pos >= b->size) {
                if (!(b->status & DSBSTATUS_LOOPING)) {
                    b->mix_pos = b->size;
                    break;
                }
                b->mix_pos %= b->size;
            }
        }
        b->ends[slot] = b->mix_pos + 1;
    }
    if (!active) return 0;
    for (int i = 0; i < FRAMES * 2; ++i)
        d->output[slot][i] = (short)(mix[i] > 32767 ? 32767 : mix[i] < -32768 ? -32768 : mix[i]);
    return 1;
}

static void finish_block(MyDS *d, int slot) {
    for (MyDSBuffer *b = d->buffers; b; b = b->next) {
        if (!b->ends[slot]) continue;
        b->play_pos = b->ends[slot] - 1;
        b->ends[slot] = 0;
        if (b->play_pos == b->size) {
            b->status = 0;
            seek_buffer(b, 0);
        }
    }
}

static void pump(MyDS *d) {
    EnterCriticalSection(&d->lock);
    while (d->queued && (d->headers[d->head].dwFlags & WHDR_DONE)) {
        finish_block(d, d->head);
        d->head = (d->head + 1) % BLOCKS;
        --d->queued;
    }
    while (d->queued < BLOCKS && !d->failed) {
        int slot = (d->head + d->queued) % BLOCKS;
        if (!mix_block(d, slot)) break;
        WAVEHDR *h = &d->headers[slot];
        h->dwFlags &= ~WHDR_DONE;
        LeaveCriticalSection(&d->lock);
        MMRESULT rc = d->write(d->wave, h, sizeof *h);
        EnterCriticalSection(&d->lock);
        if (rc != MMSYSERR_NOERROR) {
            d->failed = 1;
            for (MyDSBuffer *b = d->buffers; b; b = b->next) {
                b->status = 0;
                seek_buffer(b, b->play_pos);
            }
            break;
        }
        ++d->queued;
    }
    LeaveCriticalSection(&d->lock);
}

static DWORD WINAPI mixer_thread(void *arg) {
    MyDS *d = arg;
    while (!InterlockedCompareExchange(&d->quit, 0, 0)) {
        pump(d);
        /* Poll as a fallback for older drivers which coalesce notifications.
         * An idle device consumes no timer ticks and queues no silence. */
        WaitForSingleObject(d->wake, d->queued ? 25 : INFINITE);
    }
    return 0;
}

static void close_output(MyDS *d) {
    if (d->thread) {
        InterlockedExchange(&d->quit, 1);
        SetEvent(d->wake);
        WaitForSingleObject(d->thread, INFINITE);
        CloseHandle(d->thread);
        d->thread = NULL;
    }
    if (d->wave) {
        d->reset(d->wave);
        while (d->prepared)
            d->unprepare(d->wave, &d->headers[--d->prepared], sizeof(WAVEHDR));
        d->close(d->wave);
        d->wave = NULL;
    }
    if (d->wake) CloseHandle(d->wake);
    if (d->winmm) FreeLibrary(d->winmm);
    d->wake = NULL;
    d->winmm = NULL;
}

static int open_output(MyDS *d) {
    if (d->thread) return !d->failed;
    WAVEFORMATEX f = { WAVE_FORMAT_PCM, 2, MIX_RATE, MIX_RATE * 4, 4, 16, 0 };
    DWORD tid;
    d->winmm = LoadLibraryA("WINMM.DLL");
    if (!d->winmm) return 0;
    /* Resolve WinMM lazily so the original per-game DLL recipe still works. */
#define LOAD(member, name) do { \
    FARPROC proc = GetProcAddress(d->winmm, #name); \
    if (!proc) goto fail; \
    memcpy(&d->member, &proc, sizeof proc); \
} while (0)
    LOAD(open, waveOutOpen);
    LOAD(prepare, waveOutPrepareHeader);
    LOAD(write, waveOutWrite);
    LOAD(reset, waveOutReset);
    LOAD(unprepare, waveOutUnprepareHeader);
    LOAD(close, waveOutClose);
#undef LOAD
    d->wake = CreateEventA(NULL, FALSE, FALSE, NULL);
    if (!d->wake) goto fail;
    HWAVEOUT wave = NULL;
    if (d->open(&wave, WAVE_MAPPER, &f, (DWORD_PTR)d->wake, 0, CALLBACK_EVENT) != MMSYSERR_NOERROR)
        goto fail;
    d->wave = wave;
    for (int slot = 0; slot < BLOCKS; ++slot) {
        WAVEHDR *h = &d->headers[slot];
        memset(h, 0, sizeof *h);
        h->lpData = (char *)d->output[slot];
        h->dwBufferLength = sizeof d->output[slot];
        if (d->prepare(wave, h, sizeof *h) != MMSYSERR_NOERROR) goto fail;
        ++d->prepared;
    }
    d->thread = CreateThread(NULL, 0, mixer_thread, d, 0, &tid);
    if (d->thread) return 1;
fail:
    close_output(d);
    return 0;
}

static HRESULT STDMETHODCALLTYPE DSB_QueryInterface(MyDSBuffer *b, const void *riid, void **ppv) {
    (void)b;
    (void)riid;
    if (!ppv) return DSERR_INVALIDPARAM;
    *ppv = NULL;
    return DSERR_NOINTERFACE;
}
static ULONG STDMETHODCALLTYPE DSB_AddRef(MyDSBuffer *b) { return (ULONG)InterlockedIncrement(&b->ref); }
static ULONG STDMETHODCALLTYPE DSB_Release(MyDSBuffer *b) {
    ULONG r = (ULONG)InterlockedDecrement(&b->ref);
    if (r == 0) {
        MyDS *d = b->device;
        EnterCriticalSection(&d->lock);
        MyDSBuffer **link = &d->buffers;
        while (*link != b) link = &(*link)->next;
        *link = b->next;
        LeaveCriticalSection(&d->lock);
        free(b->data);
        free(b->pcm);
        free(b);
        DS_Release(d);
    }
    return r;
}
static HRESULT STDMETHODCALLTYPE DSB_GetCaps(MyDSBuffer *b, DSBCAPS_MIN *c) {
    if (!c || c->dwSize < sizeof(DSBCAPS_MIN)) return DSERR_INVALIDPARAM;
    ZeroMemory(c, sizeof *c);
    c->dwSize = sizeof(DSBCAPS_MIN);
    c->dwFlags = b->flags;
    c->dwBufferBytes = b->size;
    return DS_OK;
}
static HRESULT STDMETHODCALLTYPE DSB_GetCurrentPosition(MyDSBuffer *b, DWORD *play_pos, DWORD *write_pos) {
    EnterCriticalSection(&b->device->lock);
    if (play_pos) *play_pos = b->play_pos;
    if (write_pos) *write_pos = b->mix_pos % b->size;
    LeaveCriticalSection(&b->device->lock);
    return DS_OK;
}
static HRESULT STDMETHODCALLTYPE DSB_GetFormat(MyDSBuffer *b, WAVEFORMATEX *pwfx, DWORD sz, DWORD *written) {
    if (written) *written = sizeof(WAVEFORMATEX);
    if (pwfx && sz >= sizeof(WAVEFORMATEX)) memcpy(pwfx, &b->wfx, sizeof(WAVEFORMATEX));
    return DS_OK;
}
static HRESULT STDMETHODCALLTYPE DSB_GetVolume(MyDSBuffer *b, LONG *v) { if (v) *v = b->volume; return DS_OK; }
static HRESULT STDMETHODCALLTYPE DSB_GetPan(MyDSBuffer *b, LONG *p) { if (p) *p = b->pan; return DS_OK; }
static HRESULT STDMETHODCALLTYPE DSB_GetFrequency(MyDSBuffer *b, DWORD *f) { if (f) *f = b->freq; return DS_OK; }
static HRESULT STDMETHODCALLTYPE DSB_GetStatus(MyDSBuffer *b, DWORD *s) {
    EnterCriticalSection(&b->device->lock);
    if (s) *s = b->status;
    LeaveCriticalSection(&b->device->lock);
    return DS_OK;
}
static HRESULT STDMETHODCALLTYPE DSB_Initialize(MyDSBuffer *b, void *ds, const DSBUFFERDESC_MIN *d) {
    (void)b; (void)ds; (void)d;
    return DS_OK;
}
static HRESULT STDMETHODCALLTYPE DSB_Lock(MyDSBuffer *b, DWORD off, DWORD bytes, void **p1, DWORD *l1, void **p2, DWORD *l2, DWORD flags) {
    if (flags & 0x00000001) DSB_GetCurrentPosition(b, NULL, &off);
    if (flags & 0x00000002) bytes = b->size;
    if (b->size == 0 || !b->data) return DSERR_INVALIDPARAM;
    off %= b->size;
    if (bytes > b->size) bytes = b->size;
    DWORD first = bytes;
    if (first > b->size - off) first = b->size - off;
    DWORD second = bytes - first;
    if (p1) *p1 = b->data + off;
    if (l1) *l1 = first;
    if (p2) *p2 = second ? b->data : NULL;
    if (l2) *l2 = second;
    return DS_OK;
}
static HRESULT STDMETHODCALLTYPE DSB_Play(MyDSBuffer *b, DWORD res, DWORD prio, DWORD flags) {
    (void)res; (void)prio;
    MyDS *d = b->device;
    EnterCriticalSection(&d->lock);
    if (!open_output(d)) {
        LeaveCriticalSection(&d->lock);
        return DSERR_NODRIVER;
    }
    b->status = DSBSTATUS_PLAYING | ((flags & 1) ? DSBSTATUS_LOOPING : 0);
    SetEvent(d->wake);
    LeaveCriticalSection(&d->lock);
    return DS_OK;
}
static HRESULT STDMETHODCALLTYPE DSB_SetCurrentPosition(MyDSBuffer *b, DWORD pos) {
    EnterCriticalSection(&b->device->lock);
    seek_buffer(b, pos);
    LeaveCriticalSection(&b->device->lock);
    return DS_OK;
}
static HRESULT STDMETHODCALLTYPE DSB_SetFormat(MyDSBuffer *b, const WAVEFORMATEX *pwfx) {
    WAVEFORMATEX f;
    if (!pcm_format(&f, pwfx) || b->size % f.nBlockAlign) return DSERR_BADFORMAT;
    EnterCriticalSection(&b->device->lock);
    /* A primary buffer starts as 16-bit PCM. The same zero bytes would
     * play as a full-scale DC offset if a game switched it to 8-bit. */
    if (b->wfx.wBitsPerSample != f.wBitsPerSample) {
        memset(b->data, f.wBitsPerSample == 8 ? 128 : 0, b->size);
        memset(b->pcm, f.wBitsPerSample == 8 ? 128 : 0, b->size);
    }
    b->wfx = f;
    b->freq = f.nSamplesPerSec;
    seek_buffer(b, 0);
    LeaveCriticalSection(&b->device->lock);
    return DS_OK;
}
static HRESULT STDMETHODCALLTYPE DSB_SetVolume(MyDSBuffer *b, LONG v) {
    if (v > 0 || v < -10000) return DSERR_INVALIDPARAM;
    EnterCriticalSection(&b->device->lock);
    b->volume = v;
    update_gain(b);
    LeaveCriticalSection(&b->device->lock);
    return DS_OK;
}
static HRESULT STDMETHODCALLTYPE DSB_SetPan(MyDSBuffer *b, LONG p) {
    if (p < -10000 || p > 10000) return DSERR_INVALIDPARAM;
    EnterCriticalSection(&b->device->lock);
    b->pan = p;
    update_gain(b);
    LeaveCriticalSection(&b->device->lock);
    return DS_OK;
}
static HRESULT STDMETHODCALLTYPE DSB_SetFrequency(MyDSBuffer *b, DWORD f) {
    if (f > 100000) return DSERR_INVALIDPARAM;
    EnterCriticalSection(&b->device->lock);
    b->freq = f ? f : b->wfx.nSamplesPerSec;
    LeaveCriticalSection(&b->device->lock);
    return DS_OK;
}
static HRESULT STDMETHODCALLTYPE DSB_Stop(MyDSBuffer *b) {
    EnterCriticalSection(&b->device->lock);
    b->status = 0;
    seek_buffer(b, b->play_pos);
    LeaveCriticalSection(&b->device->lock);
    return DS_OK;
}
static int valid_range(MyDSBuffer *b, void *ptr, DWORD len) {
    if (!len) return 1;
    DWORD_PTR off = (DWORD_PTR)ptr - (DWORD_PTR)b->data;
    return off < b->size && len <= b->size - off;
}
static HRESULT STDMETHODCALLTYPE DSB_Unlock(MyDSBuffer *b, void *p1, DWORD l1, void *p2, DWORD l2) {
    if (!valid_range(b, p1, l1) || !valid_range(b, p2, l2)) return DSERR_INVALIDPARAM;
    EnterCriticalSection(&b->device->lock);
    if (l1) memcpy(b->pcm + ((BYTE *)p1 - b->data), p1, l1);
    if (l2) memcpy(b->pcm + ((BYTE *)p2 - b->data), p2, l2);
    LeaveCriticalSection(&b->device->lock);
    return DS_OK;
}
static HRESULT STDMETHODCALLTYPE DSB_Restore(MyDSBuffer *b) { (void)b; return DS_OK; }

static void *g_dsb_vtbl[] = {
    DSB_QueryInterface, DSB_AddRef, DSB_Release,
    DSB_GetCaps, DSB_GetCurrentPosition, DSB_GetFormat, DSB_GetVolume, DSB_GetPan,
    DSB_GetFrequency, DSB_GetStatus, DSB_Initialize, DSB_Lock, DSB_Play,
    DSB_SetCurrentPosition, DSB_SetFormat, DSB_SetVolume, DSB_SetPan, DSB_SetFrequency,
    DSB_Stop, DSB_Unlock, DSB_Restore
};

static HRESULT make_buffer(MyDS *d, const DSBUFFERDESC_MIN *desc, void **out) {
    WAVEFORMATEX f = { WAVE_FORMAT_PCM, 2, MIX_RATE, MIX_RATE * 4, 4, 16, 0 };
    DWORD size = (desc && desc->dwBufferBytes) ? desc->dwBufferBytes : 32768;
    *out = NULL;
    if (desc && desc->lpwfxFormat && !pcm_format(&f, desc->lpwfxFormat)) return DSERR_BADFORMAT;
    if (size % f.nBlockAlign || size > 0x0fffffff) return DSERR_INVALIDPARAM;
    MyDSBuffer *b = (MyDSBuffer *)calloc(1, sizeof *b);
    if (!b) return DSERR_OUTOFMEMORY;
    b->data = (BYTE *)malloc(size);
    b->pcm = (BYTE *)malloc(size);
    if (!b->data || !b->pcm) {
        free(b->data);
        free(b->pcm);
        free(b);
        return DSERR_OUTOFMEMORY;
    }
    memset(b->data, f.wBitsPerSample == 8 ? 128 : 0, size);
    memset(b->pcm, f.wBitsPerSample == 8 ? 128 : 0, size);
    b->vtbl = g_dsb_vtbl;
    b->ref = 1;
    b->flags = desc ? desc->dwFlags : 0;
    b->wfx = f;
    b->freq = f.nSamplesPerSec;
    b->size = size;
    b->left = b->right = 32768;
    b->device = d;
    InterlockedIncrement(&d->ref);
    EnterCriticalSection(&d->lock);
    b->next = d->buffers;
    d->buffers = b;
    LeaveCriticalSection(&d->lock);
    *out = b;
    return DS_OK;
}

static HRESULT STDMETHODCALLTYPE DS_QueryInterface(MyDS *d, const void *riid, void **ppv) {
    (void)riid;
    if (!ppv) return DSERR_INVALIDPARAM;
    *ppv = d;
    InterlockedIncrement(&d->ref);
    return DS_OK;
}
static ULONG STDMETHODCALLTYPE DS_AddRef(MyDS *d) { return (ULONG)InterlockedIncrement(&d->ref); }
static ULONG STDMETHODCALLTYPE DS_Release(MyDS *d) {
    ULONG r = (ULONG)InterlockedDecrement(&d->ref);
    if (r == 0) {
        close_output(d);
        DeleteCriticalSection(&d->lock);
        free(d);
    }
    return r;
}
static HRESULT STDMETHODCALLTYPE DS_CreateSoundBuffer(MyDS *d, const DSBUFFERDESC_MIN *desc, void **ppBuf, void *unk) {
    (void)unk;
    if (!ppBuf) return DSERR_INVALIDPARAM;
    return make_buffer(d, desc, ppBuf);
}
static HRESULT STDMETHODCALLTYPE DS_GetCaps(MyDS *d, DSCAPS_MIN *c) {
    (void)d;
    if (!c || c->dwSize < sizeof(DSCAPS_MIN)) return DSERR_INVALIDPARAM;
    ZeroMemory(c, sizeof *c);
    c->dwSize = sizeof(DSCAPS_MIN);
    c->dwFlags = 0x000001FF;
    c->dwMinSecondarySampleRate = 8000;
    c->dwMaxSecondarySampleRate = 48000;
    c->dwPrimaryBuffers = 1;
    return DS_OK;
}
static HRESULT STDMETHODCALLTYPE DS_DuplicateSoundBuffer(MyDS *d, MyDSBuffer *src, void **ppDst) {
    if (!src || src->device != d || !ppDst) return DSERR_INVALIDPARAM;
    DSBUFFERDESC_MIN desc = { sizeof(desc), src->flags, src->size, 0, &src->wfx };
    HRESULT rc = make_buffer(d, &desc, ppDst);
    if (rc != DS_OK) return rc;
    MyDSBuffer *b = *ppDst;
    EnterCriticalSection(&d->lock);
    memcpy(b->data, src->pcm, b->size);
    memcpy(b->pcm, src->pcm, b->size);
    b->freq = src->freq;
    b->volume = src->volume;
    b->pan = src->pan;
    update_gain(b);
    LeaveCriticalSection(&d->lock);
    return DS_OK;
}
static HRESULT STDMETHODCALLTYPE DS_SetCooperativeLevel(MyDS *d, HWND hwnd, DWORD level) { (void)d; (void)hwnd; (void)level; return DS_OK; }
static HRESULT STDMETHODCALLTYPE DS_Compact(MyDS *d) { (void)d; return DS_OK; }
static HRESULT STDMETHODCALLTYPE DS_GetSpeakerConfig(MyDS *d, DWORD *cfg) { if (cfg) *cfg = d->speaker; return DS_OK; }
static HRESULT STDMETHODCALLTYPE DS_SetSpeakerConfig(MyDS *d, DWORD cfg) { d->speaker = cfg; return DS_OK; }
static HRESULT STDMETHODCALLTYPE DS_Initialize(MyDS *d, const GUID *guid) { (void)d; (void)guid; return DS_OK; }

static void *g_ds_vtbl[] = {
    DS_QueryInterface, DS_AddRef, DS_Release,
    DS_CreateSoundBuffer, DS_GetCaps, DS_DuplicateSoundBuffer,
    DS_SetCooperativeLevel, DS_Compact, DS_GetSpeakerConfig,
    DS_SetSpeakerConfig, DS_Initialize
};

__declspec(dllexport) HRESULT WINAPI DirectSoundCreate(const GUID *guid, void **ppDS, void *unk) {
    (void)guid; (void)unk;
    if (!ppDS) return DSERR_INVALIDPARAM;
    MyDS *d = (MyDS *)calloc(1, sizeof(MyDS));
    if (!d) { *ppDS = NULL; return DSERR_OUTOFMEMORY; }
    InitializeCriticalSection(&d->lock);
    d->vtbl = g_ds_vtbl;
    d->ref = 1;
    d->speaker = 2;
    *ppDS = d;
    return DS_OK;
}

__declspec(dllexport) HRESULT WINAPI DirectSoundEnumerateA(void *cb, void *ctx) {
    typedef BOOL (CALLBACK *PFN)(LPGUID, LPCSTR, LPCSTR, LPVOID);
    if (cb) ((PFN)cb)(NULL, "Primary Sound Driver", "", ctx);
    return DS_OK;
}

#ifdef RB_DSOUND_STANDALONE
/* Manual Win98 build on toolchains whose default runtime requires UCRT. */
BOOL WINAPI DllMain(HINSTANCE module, DWORD reason, LPVOID reserved) {
    (void)module; (void)reason; (void)reserved;
    return TRUE;
}
#endif
