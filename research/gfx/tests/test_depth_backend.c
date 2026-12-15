/* Actual GLR completion/dispatch with real QEMU event/thread/atomic code.
 * BQL ownership, VM-stop delivery and the reset/error GL calls are simulated.
 * This neither opens a GPU nor runs a guest. */
#include ATI_GLR_SOURCE
#include "qemu/processor.h"

__thread CPUState *current_cpu;
static __thread bool test_bql;
static int stops;
void qemu_system_vmstop_request(RunState state)
{
    g_assert_cmpint(state, ==, RUN_STATE_INTERNAL_ERROR);
    stops++;
}
bool bql_locked(void) { return test_bql; }
void bql_lock_impl(const char *file, int line)
{ (void)file; (void)line; g_assert_false(test_bql); test_bql=true; }
void bql_unlock(void) { g_assert_true(test_bql); test_bql=false; }

typedef struct Case {
    ATIRenderer renderer;
    ATIDepthReadJob *job;
    QemuEvent *address;
    QemuEvent start, published, allow_signal, entered, future, future_started;
    bool hold_signal, blocked, ok, vcpu;
    int stage, destroyed, wait_calls;
} Case;
static __thread Case *active;
void __real_qemu_event_set(QemuEvent *);
void __real_qemu_event_wait(QemuEvent *);
void __real_qemu_event_destroy(QemuEvent *);
void __wrap_qemu_event_set(QemuEvent *event)
{
    Case *c=active;
    if (c && event==c->address) {
        qatomic_store_release(&c->stage,1);
        __real_qemu_event_set(&c->published);
        if (c->hold_signal) __real_qemu_event_wait(&c->allow_signal);
    }
    __real_qemu_event_set(event);
    if (c && event==c->address) qatomic_store_release(&c->stage,2);
}
void __wrap_qemu_event_wait(QemuEvent *event)
{
    Case *c=active;
    if (c && event==c->address) {
        c->wait_calls++;
        g_assert_cmpint(test_bql, ==, !c->vcpu);
        g_assert_cmpint(c->renderer.waiting, ==, c->vcpu);
        __real_qemu_event_set(&c->entered);
    }
    __real_qemu_event_wait(event);
}
void __wrap_qemu_event_destroy(QemuEvent *event)
{
    if (active && event==active->address) {
        g_assert_cmpint(qatomic_load_acquire(&active->stage), ==, 2);
        active->destroyed++;
    }
    __real_qemu_event_destroy(event);
}
static ATIDepthReadJob *job_new(void)
{
    ATIDepthReadJob *job=g_new0(ATIDepthReadJob,1);
    qemu_event_init(&job->event,false);
    job->references=2;
    job->data=g_malloc0(8);
    return job;
}
static void *worker(void *opaque)
{
    Case *c=opaque;
    active=c;
    qemu_event_wait(&c->start);
    if (c->blocked) qemu_event_wait(&c->entered);
    c->job->data[0]=0x5a;
    glr_depth_read_complete(c->job,c->ok);
    qemu_event_set(&c->future_started);
    qemu_event_wait(&c->future); /* Unrelated later work must not delay owner. */
    active=NULL;
    return NULL;
}
/* mode0=fast poll/free,1=done-before-wait,2=blocked wait,3=cancel queued owner. */
static void lifecycle(unsigned mode, bool vcpu, bool ok)
{
    Case c={.hold_signal=mode!=2,.blocked=mode==2,.ok=ok,.vcpu=vcpu};
    QemuThread thread;
    c.job=job_new();c.address=&c.job->event;
    qemu_event_init(&c.start,false);qemu_event_init(&c.published,false);
    qemu_event_init(&c.allow_signal,false);qemu_event_init(&c.entered,false);
    qemu_event_init(&c.future,false);qemu_event_init(&c.future_started,false);
    active=&c;test_bql=true;current_cpu=vcpu ? (CPUState *)&c : NULL;
    qemu_thread_create(&thread,"depth-complete",worker,&c,QEMU_THREAD_JOINABLE);
    if (mode==3) ati_glr_depth_read_unref(c.job);
    qemu_event_set(&c.start);
    if (mode==2) {
        g_assert_cmpint(ati_glr_depth_read_wait(&c.renderer,c.job), ==, ok);
        g_assert_cmpint(c.wait_calls, >, 0);
    } else {
        qemu_event_wait(&c.published);
        if (mode!=3) {
            g_assert_true(ati_glr_depth_read_done(c.job));
            g_assert_cmpint(ati_glr_depth_read_ok(c.job), ==, ok);
            if (mode==1)
                g_assert_cmpint(ati_glr_depth_read_wait(&c.renderer,c.job), ==, ok);
        }
    }
    if (mode!=3) {
        if (ok) g_assert_cmpuint(ati_glr_depth_read_data(c.job)[0], ==, 0x5a);
        else g_assert_null(ati_glr_depth_read_data(c.job));
        ati_glr_depth_read_unref(c.job);
    }
    g_assert_true(test_bql);g_assert_false(c.renderer.waiting);
    if (mode!=2) { g_assert_cmpint(c.destroyed, ==, 0);qemu_event_set(&c.allow_signal); }
    qemu_event_wait(&c.future_started);
    g_assert_cmpint(c.destroyed, ==, 1);
    qemu_event_set(&c.future);qemu_thread_join(&thread);
    active=NULL;current_cpu=NULL;
    qemu_event_destroy(&c.start);qemu_event_destroy(&c.published);
    qemu_event_destroy(&c.allow_signal);qemu_event_destroy(&c.entered);
    qemu_event_destroy(&c.future);qemu_event_destroy(&c.future_started);
}
static unsigned finish_calls, deleted_tex, deleted_fbo, detached;
static void mock_finish(void) { finish_calls++; }
static void mock_bind(GLenum target,GLuint name) { (void)target;(void)name; }
static void mock_attach(GLenum target,GLenum point,GLenum type,GLuint name,GLint level)
{ (void)target;(void)point;(void)type;(void)level;g_assert_cmpuint(name,==,0);detached++; }
static void mock_delete_tex(GLsizei count,const GLuint *names)
{ (void)names;deleted_tex+=count; }
static void mock_delete_fbo(GLsizei count,const GLuint *names)
{ (void)names;deleted_fbo+=count; }
static void reset_and_failures(void)
{
    ATIRenderer r={.depth_memory_enabled=true};
    GLRCmd c={.kind=CMD_DEPTH_RESET};
    r.gl.Finish=mock_finish;r.gl.BindFramebuffer=mock_bind;
    r.gl.FramebufferTexture2D=mock_attach;
    r.gl.DeleteTextures=mock_delete_tex;r.gl.DeleteFramebuffers=mock_delete_fbo;
    for (unsigned i=0;i<2;i++) {
        unsigned slot=i ? 7 : 0;
        r.depths[slot].used=true;r.depths[slot].tex=10+i;r.depths[slot].fbo=20+i;
        r.targets[i].used=true;r.targets[i].shared_depth=true;r.targets[i].depth_slot=slot;
    }
    r.targets[2].used=true;r.targets[2].depth_mc=0x1234;r.bound=&r.targets[0];
    glr_depth_dispatch(&r,&c);
    g_assert_cmpuint(finish_calls,==,1);g_assert_cmpuint(deleted_tex,==,2);
    g_assert_cmpuint(deleted_fbo,==,2);g_assert_cmpuint(detached,==,4);
    g_assert_null(r.bound);g_assert_false(r.targets[0].shared_depth);
    g_assert_false(r.targets[1].shared_depth);g_assert_cmpuint(r.targets[2].depth_mc,==,0x1234);
    for (unsigned i=0;i<ATI_DEPTH_SLOTS;i++) g_assert_false(r.depths[i].used);
    c=(GLRCmd){.kind=CMD_DEPTH_CLEAR,.depth_slot=ATI_DEPTH_SLOTS};
    glr_depth_dispatch(&r,&c);
    g_assert_true(r.depth_failed);g_assert_cmpint(stops,==,1);
    c=(GLRCmd){.kind=CMD_DEPTH_UPLOAD,.depth_slot=ATI_DEPTH_SLOTS};
    glr_depth_dispatch(&r,&c);g_assert_cmpint(stops,==,1);
    ATIDepthReadJob *job=job_new();
    c=(GLRCmd){.kind=CMD_DEPTH_READ,.depth_job=job,.depth_slot=0};
    glr_depth_dispatch(&r,&c);
    g_assert_true(ati_glr_depth_read_done(job));g_assert_false(ati_glr_depth_read_ok(job));
    g_assert_null(ati_glr_depth_read_data(job));g_assert_null(c.depth_job);
    ati_glr_depth_read_unref(job);g_assert_cmpint(stops,==,1);
}
static GLenum mock_no_error(void) { return GL_NO_ERROR; }
static GLenum mock_incomplete(GLenum target) { (void)target;return 0x8cdd; }
static void mock_attachment(GLenum target,GLenum point,GLenum type,GLuint name,GLint level)
{ (void)target;(void)point;(void)type;(void)name;(void)level; }
static void bind_error(void)
{
    ATIRenderer r={.depth_memory_enabled=true};
    GLRCmd c={0};
    stops=0;
    r.targets[0]=(GLRTarget){.used=true,.mc=0x1000,.pitch=64,
        .fmt=ATI_FMT_ARGB8888,.w=16,.h=TARGET_H,.fbo=12};
    r.depths[0]=(GLRDepth){.used=true,.tex=33,.fbo=34,
        .img={.pitch=32,.w=16,.h=16,.fmt=16}};
    r.gl.GetError=mock_no_error;r.gl.CheckFramebufferStatus=mock_incomplete;
    r.gl.BindFramebuffer=mock_bind;r.gl.FramebufferTexture2D=mock_attachment;
    c.st.color=(ATIImage){.mc=0x1000,.pitch=64,.w=16,.h=16,.fmt=ATI_FMT_ARGB8888};
    c.st.depth_memory=true;c.st.depth_image=r.depths[0].img;
    glr_draw(&r,&c);
    g_assert_true(r.depth_failed);g_assert_cmpint(stops,==,1);
    g_assert_null(r.bound);
}
int main(void)
{
    for (unsigned i=0;i<250;i++) {
        lifecycle(0,true,true);lifecycle(1,true,true);
        lifecycle(2,true,true);lifecycle(2,false,true);
        lifecycle(2,true,false);lifecycle(3,true,true);
    }
    reset_and_failures();bind_error();
    puts("1500 real-thread depth completion/wait/cancel controls and reset/sticky-failure controls passed");
    return 0;
}
