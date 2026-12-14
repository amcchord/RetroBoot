/* Exercise the production buffer and queue code without Windows or a VM.
 * WinMM owns a header until the test explicitly signals its completion. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define RB_DSOUND_TEST
#define WINAPI
#define CALLBACK
#define STDMETHODCALLTYPE
#define __declspec(attr)
#define FALSE 0
#define WAVE_FORMAT_PCM 1
#define CALLBACK_EVENT 0x50000
#define WAVE_MAPPER (~0u)
#define MMSYSERR_NOERROR 0
#define WHDR_DONE 1
#define INFINITE (~0u)
#define ZeroMemory(p, n) memset(p, 0, n)
typedef uint32_t DWORD, ULONG, HRESULT, MMRESULT;
typedef int32_t LONG;
typedef uintptr_t DWORD_PTR;
typedef unsigned char BYTE;
typedef int BOOL, CRITICAL_SECTION;
typedef void *HANDLE, *HWND, *HWAVEOUT, *HMODULE, *LPGUID, *LPVOID;
typedef void GUID;
typedef const char *LPCSTR;
typedef void (*FARPROC)(void);
typedef struct {
    uint16_t wFormatTag, nChannels;
    DWORD nSamplesPerSec, nAvgBytesPerSec;
    uint16_t nBlockAlign, wBitsPerSample, cbSize;
} WAVEFORMATEX, *LPWAVEFORMATEX;
typedef struct { char *lpData; DWORD dwBufferLength, dwFlags; } WAVEHDR;

static int handles, opens, headers, writes, fail_open, fail_prepare, fail_write;
static LONG InterlockedIncrement(LONG *v) { return ++*v; }
static LONG InterlockedDecrement(LONG *v) { return --*v; }
static LONG InterlockedExchange(LONG *v, LONG n) { LONG old = *v; *v = n; return old; }
static LONG InterlockedCompareExchange(LONG *v, LONG n, LONG c) { return *v == c ? InterlockedExchange(v, n) : *v; }
static void InitializeCriticalSection(int *n) { *n = 0; }
static void EnterCriticalSection(int *n) { assert(!*n); ++*n; }
static void LeaveCriticalSection(int *n) { assert(*n == 1); --*n; }
static void DeleteCriticalSection(int *n) { assert(!*n); }
static void CloseHandle(HANDLE h) { assert(h && handles > 0); --handles; }
static HANDLE CreateEventA(void *a, int b, int c, void *d) {
    assert(!a && !b && !c && !d);
    ++handles;
    return &handles;
}
static void SetEvent(HANDLE h) { assert(h); }
static void WaitForSingleObject(HANDLE h, DWORD ms) { assert(h && ms == INFINITE); }
static HANDLE CreateThread(void *a, DWORD b, DWORD (*run)(void *), void *arg, DWORD flags, DWORD *tid) {
    assert(!a && !b && run && arg && !flags && tid);
    ++handles;  /* Tests drive pump() deterministically. */
    return &handles;
}
static HMODULE LoadLibraryA(const char *name) { assert(!strcmp(name, "WINMM.DLL")); ++handles; return &handles; }
static void FreeLibrary(HMODULE h) { CloseHandle(h); }
static MMRESULT waveOutOpen(HWAVEOUT *w, DWORD id, WAVEFORMATEX *f, DWORD_PTR wake, DWORD ctx, DWORD flags) {
    assert(!opens && id == WAVE_MAPPER && wake && !ctx && flags == CALLBACK_EVENT);
    assert(f->nSamplesPerSec == 22050 && f->nChannels == 2 && f->wBitsPerSample == 16 && f->nBlockAlign == 4);
    if (fail_open) return 1;
    *w = &opens;
    ++opens;
    return 0;
}
static MMRESULT waveOutPrepareHeader(HWAVEOUT w, WAVEHDR *h, DWORD n) {
    assert(w == &opens && h->lpData && n == sizeof *h);
    if (fail_prepare && headers == 1) return 1;
    ++headers;
    return 0;
}
static MMRESULT waveOutWrite(HWAVEOUT w, WAVEHDR *h, DWORD n) {
    assert(w == &opens && headers && h->dwBufferLength && !(h->dwFlags & WHDR_DONE) && n == sizeof *h);
    ++writes;
    return fail_write;
}
static MMRESULT waveOutReset(HWAVEOUT w) { assert(w == &opens); return 0; }
static MMRESULT waveOutUnprepareHeader(HWAVEOUT w, WAVEHDR *h, DWORD n) {
    assert(w == &opens && headers > 0 && h && n == sizeof *h);
    --headers;
    return 0;
}
static MMRESULT waveOutClose(HWAVEOUT w) { assert(!headers && w == &opens); --opens; return 0; }
static FARPROC GetProcAddress(HMODULE h, const char *name) {
    assert(h);
#define API(fn) if (!strcmp(name, #fn)) return (FARPROC)fn
    API(waveOutOpen);
    API(waveOutPrepareHeader);
    API(waveOutWrite);
    API(waveOutReset);
    API(waveOutUnprepareHeader);
    API(waveOutClose);
#undef API
    return NULL;
}

#include "lego_dsound.c"

static MyDS *device(void) {
    void *d;
    assert(!handles && !opens && !headers);
    writes = 0;
    assert(DirectSoundCreate(NULL, &d, NULL) == DS_OK);
    return d;
}
static MyDSBuffer *buffer(MyDS *d, DWORD size, int channels, int bits, DWORD rate) {
    void *b;
    WAVEFORMATEX f = { WAVE_FORMAT_PCM, channels, rate, 0, 0, bits, 0 };
    DSBUFFERDESC_MIN desc = { sizeof desc, 0, size, 0, &f };
    assert(DS_CreateSoundBuffer(d, &desc, &b, NULL) == DS_OK);
    return b;
}
static void complete(MyDS *d) {
    assert(d->queued > 0);
    d->headers[d->head].dwFlags |= WHDR_DONE;
    pump(d);
}
static void oneshot(void) {
    MyDS *d = device();
    MyDSBuffer *b = buffer(d, 4, 1, 8, 11025);
    BYTE samples[] = { 128, 255, 0, 128 };
    memcpy(b->data, samples, 4);
    assert(DSB_Unlock(b, b->data, 4, NULL, 0) == DS_OK);
    assert(DSB_Play(b, 0, 0, 0) == DS_OK);
    pump(d);
    DWORD status;
    DSB_GetStatus(b, &status);
    assert(status == DSBSTATUS_PLAYING && writes == 1);
    short *p = (short *)d->headers[0].lpData;
    assert(p[0] == 0 && p[4] == 32512 && p[7] == 32512 && p[8] == -32768 && p[16] == 0);
    pump(d);
    assert(writes == 1); /* no driver completion, no fabricated progress */
    complete(d);
    DSB_GetStatus(b, &status);
    assert(!status && !d->queued && writes == 1);
    DS_Release(d);
    DSB_Release(b);
}
static void streaming(void) {
    MyDS *d = device();
    MyDSBuffer *b = buffer(d, 10, 1, 8, MIX_RATE);
    void *first, *second;
    DWORD n, m, p, w;
    DSB_Lock(b, 8, 5, &first, &n, &second, &m, 0);
    assert(n == 2 && m == 3);
    memset(first, 132, n);
    memset(second, 136, m);
    assert(DSB_Unlock(b, first, 3, NULL, 0) == DSERR_INVALIDPARAM);
    assert(DSB_Unlock(b, first, n, second, m) == DS_OK);
    DSB_SetCurrentPosition(b, 8);
    DSB_Play(b, 0, 0, 1);
    pump(d);
    assert(writes == BLOCKS && d->output[0][0] == 1024 && d->output[0][4] == 2048);
    DSB_GetCurrentPosition(b, &p, &w);
    assert(p == 8 && w == (8 + FRAMES * BLOCKS) % 10);
    DSB_Lock(b, 0, 1, &first, &n, NULL, NULL, 1);
    assert(first == b->data + w);
    *(BYTE *)first = 144;
    DSB_Unlock(b, first, n, NULL, 0);
    complete(d);
    assert(writes == BLOCKS + 1 && d->output[0][0] == 4096);
    DSB_GetCurrentPosition(b, &p, NULL);
    assert(p == (8 + FRAMES) % 10);
    DSB_Stop(b);
    while (d->queued) complete(d);
    DSB_GetCurrentPosition(b, &w, NULL);
    assert(p == w && !b->status);
    DSB_Release(b);
    DS_Release(d);
}
/* Reproduce the AudioPCI driver returning completed headers together.
 * Draining a DMA half must leave another full half ready before the mixer
 * gets scheduled, including when the first wakeup is delayed. */
static void audiopci(void) {
    enum { PERIOD = 1376, RING = 11025 };
    MyDS *d = device();
    MyDSBuffer *b = buffer(d, RING * 2, 1, 16, MIX_RATE);
    for (int i = 0; i < RING; ++i) {
        b->data[2*i] = (BYTE)(i + 1);
        b->data[2*i+1] = (BYTE)((i + 1) >> 8);
    }
    assert(DSB_Unlock(b, b->data, b->size, NULL, 0) == DS_OK);
    assert(DSB_Play(b, 0, 0, 1) == DS_OK);
    pump(d);
    int played = 0;
    for (int tick = 0; tick < 180; ++tick) {
        int frames = tick % 9 ? PERIOD : 2 * PERIOD;
        assert(d->queued * FRAMES >= frames + PERIOD);
        assert(frames % FRAMES == 0);
        for (int n = 0; n < frames / FRAMES; ++n) {
            int slot = (d->head + n) % BLOCKS;
            assert(!(d->headers[slot].dwFlags & WHDR_DONE));
            for (int i = 0; i < FRAMES; ++i) {
                int expected = played++ % RING + 1;
                assert(d->output[slot][2*i] == expected);
                assert(d->output[slot][2*i+1] == expected);
            }
            d->headers[slot].dwFlags |= WHDR_DONE;
        }
        pump(d);
        assert(b->play_pos == (DWORD)(played % RING) * 2);
        assert(b->mix_pos == (DWORD)((played + BLOCKS * FRAMES) % RING) * 2);
    }
    DSB_Release(b);
    DS_Release(d);
}

static void mixing(void) {
    MyDS *d = device();
    MyDSBuffer *b = buffer(d, 8, 2, 16, MIX_RATE);
    short pcm[] = { 20000, -20000, 10000, -10000 };
    memcpy(b->data, pcm, sizeof pcm);
    DSB_Unlock(b, b->data, 8, NULL, 0);
    void *other;
    assert(DS_DuplicateSoundBuffer(d, b, &other) == DS_OK);
    DSB_Play(b, 0, 0, 1);
    DSB_Play(other, 0, 0, 1);
    pump(d);
    assert(opens == 1 && d->output[0][0] == 32767 && d->output[0][1] == -32768);
    DSB_Release(other);
    DSB_SetVolume(b, -600);
    DSB_SetPan(b, 10000);
    DSB_SetFrequency(b, 11025);
    complete(d);
    assert(d->output[0][0] == 0 && d->output[0][1] < -9900 && d->output[0][1] > -10100);
    assert(d->output[0][1] == d->output[0][3] && d->output[0][5] != d->output[0][1]);
    DSB_SetVolume(b, -10000);
    complete(d);
    assert(!d->output[1][0] && !d->output[1][1]);
    DSB_Release(b);
    DS_Release(d);
}
static void primary(void) {
    MyDS *d = device();
    void *result;
    DSBUFFERDESC_MIN desc = { sizeof desc, 1, 0, 0, NULL };
    WAVEFORMATEX f = { WAVE_FORMAT_PCM, 1, MIX_RATE, 0, 0, 8, 0 };
    assert(DS_CreateSoundBuffer(d, &desc, &result, NULL) == DS_OK);
    MyDSBuffer *b = result;
    assert(DSB_SetFormat(b, &f) == DS_OK);
    DSB_Play(b, 0, 0, 1);
    pump(d);
    assert(writes == BLOCKS && !d->output[0][0] && !d->output[0][1]);
    DSB_Release(b);
    DS_Release(d);
}
static void errors(void) {
    MyDS *d = device();
    MyDSBuffer *b = buffer(d, 32, 1, 8, MIX_RATE);
    WAVEFORMATEX bad = { WAVE_FORMAT_PCM, 3, 22050, 0, 0, 16, 0 };
    assert(DSB_SetFormat(b, &bad) == DSERR_BADFORMAT);
    fail_open = 1;
    assert(DSB_Play(b, 0, 0, 1) == DSERR_NODRIVER && !handles);
    fail_open = 0;
    fail_prepare = 1;
    assert(DSB_Play(b, 0, 0, 1) == DSERR_NODRIVER && !handles && !headers);
    fail_prepare = 0;
    fail_write = 1;
    assert(DSB_Play(b, 0, 0, 1) == DS_OK);
    pump(d);
    assert(!b->status && !d->queued && DSB_Play(b, 0, 0, 1) == DSERR_NODRIVER);
    DSB_Release(b);
    DS_Release(d);
}
int main(void) {
    oneshot();
    streaming();
    audiopci();
    mixing();
    primary();
    errors();
    assert(!handles && !opens && !headers);
    puts("WinMM queue, looping PCM, gain, stereo mixing and failures passed.");
    return 0;
}
