/* Actual renderer key/LRU/dispatch/failure code with simulated GL objects.
 * No GPU or guest starts. ASan verifies the real source's memory accesses. */
#include ATI_GLR_SOURCE
__thread CPUState *current_cpu;
static unsigned stops,deleted,generated;
void qemu_system_vmstop_request(RunState state)
{ g_assert_cmpint(state,==,RUN_STATE_INTERNAL_ERROR);stops++; }
static void del(GLsizei n,const GLuint *objects)
{ g_assert_cmpint(n,==,1);deleted=*objects; }
static void gen(GLsizei n,GLuint *objects)
{ for(int i=0;i<n;i++)objects[i]=++generated; }
static void mock_bind(GLenum target,GLuint object) {(void)target;(void)object;}
static void image(GLenum target,GLint level,GLint internal,GLsizei width,GLsizei height,GLint border,GLenum format,GLenum type,const void *data)
{(void)target;(void)level;(void)internal;(void)width;(void)height;(void)border;(void)format;(void)type;(void)data;}
static void parameter(GLenum target,GLenum name,GLint value)
{(void)target;(void)name;(void)value;}
static void attach(GLenum target,GLenum point,GLenum type,GLuint object,GLint level)
{(void)target;(void)point;(void)type;(void)object;(void)level;}
static ATIImage descriptor(unsigned i)
{return(ATIImage){.mc=i*4096,.pitch=64,.w=16,.h=16,.fmt=ATI_FMT_ARGB8888};}
static void setup(ATIRenderer *r)
{
    memset(r,0,sizeof(*r));stops=deleted=0;generated=1000;
    r->gl.DeleteFramebuffers=del;r->gl.DeleteTextures=del;r->gl.DeleteRenderbuffers=del;
    r->gl.GenTextures=gen;r->gl.GenFramebuffers=gen;
    r->gl.BindTexture=mock_bind;r->gl.BindFramebuffer=mock_bind;
    r->gl.TexImage2D=image;r->gl.TexParameteri=parameter;r->gl.FramebufferTexture2D=attach;
    for(unsigned i=0;i<MAX_TARGETS;i++) {
        ATIImage img=descriptor(i);
        r->targets[i]=(GLRTarget){.used=true,.mc=img.mc,.pitch=img.pitch,.fmt=img.fmt,
            .w=16,.h=TARGET_H,.tex=i+1,.fbo=i+1,.lru=i};
    }
}
static void hold(ATIRenderer *r,unsigned slot,const ATIImage *img)
{
    GLRCmd c={.kind=CMD_TARGET_HOLD,.depth_slot=slot};
    if(img)c.img=*img;
    glr_target_hold_dispatch(r,&c);
}
static void retained_replacement(void)
{
    ATIRenderer r;setup(&r);
    for(unsigned i=0;i<ATI_COLOR_SLOTS;i++){ATIImage img=descriptor(i);hold(&r,i,&img);}
    ATIImage newer=descriptor(100);
    GLRTarget *result=glr_target(&r,&newer,true);
    g_assert_true(result==&r.targets[ATI_COLOR_SLOTS]);
    for(unsigned i=0;i<ATI_COLOR_SLOTS;i++)g_assert_cmpuint(r.targets[i].mc,==,descriptor(i).mc);
    // The released old key becomes the oldest legal victim, without changing capacity.
    ATIImage next=descriptor(101);hold(&r,0,&next);
    result=glr_target(&r,&next,true);g_assert_true(result==&r.targets[0]);
    for(unsigned i=0;i<ATI_COLOR_SLOTS;i++)hold(&r,i,NULL);
    ATIImage last=descriptor(102);result=glr_target(&r,&last,true);
    g_assert_true(result==&r.targets[1]);g_assert_cmpuint(stops,==,0);
}
static void missing_read_and_writes(void)
{
    ATIRenderer r;setup(&r);uint8_t data[64];memset(data,0xa5,sizeof(data));
    ATIImage absent=descriptor(100);absent.w=4;absent.h=1;
    GLRCmd c={.kind=CMD_READ,.img=absent,.data=data,.hash=0xfeed,.result=true};
    glr_read(&r,&c);g_assert_false(c.result);g_assert_cmpuint(c.hash,==,0xfeed);
    for(unsigned i=0;i<sizeof(data);i++)g_assert_cmpuint(data[i],==,0xa5);
    g_assert_true(r.color_failed);g_assert_cmpuint(stops,==,1);
    ATIReadJob job={.img=absent,.buf=data,.len=sizeof(data),.ok=true};
    c=(GLRCmd){.kind=CMD_READ_ASYNC,.img=absent,.data=data,.job=&job};
    glr_read_async(&r,&c);g_assert_true(ati_glr_read_done(&job));g_assert_false(job.ok);
    for(unsigned i=0;i<sizeof(data);i++)g_assert_cmpuint(data[i],==,0xa5);
    g_assert_cmpuint(stops,==,1);
    setup(&r);c=(GLRCmd){.img=absent};glr_fill(&r,&c);
    g_assert_true(r.color_failed);g_assert_cmpuint(stops,==,1);
    setup(&r);c=(GLRCmd){.img=absent};glr_clearz(&r,&c);
    g_assert_true(r.color_failed);g_assert_cmpuint(stops,==,1);
    setup(&r);c=(GLRCmd){0};c.st.color=absent;glr_draw(&r,&c);
    g_assert_true(r.color_failed);g_assert_cmpuint(stops,==,1);
}
static void invalid_slot_and_exhaustion(void)
{
    ATIRenderer r;setup(&r);hold(&r,ATI_COLOR_SLOTS,NULL);
    g_assert_true(r.color_failed);g_assert_cmpuint(stops,==,1);
    setup(&r);ATIImage first=descriptor(0);hold(&r,0,&first);
    // Simulated corrupt duplicate-key state tests the otherwise unreachable
    // no-victim guard; only eight keys can be retained in normal operation.
    for(unsigned i=1;i<MAX_TARGETS;i++)r.targets[i].mc=0;
    ATIImage absent=descriptor(100);g_assert_null(glr_target(&r,&absent,true));
    g_assert_true(r.color_failed);g_assert_cmpuint(stops,==,1);
}
int main(void)
{
    for(unsigned i=0;i<1000;i++)retained_replacement();
    missing_read_and_writes();invalid_slot_and_exhaustion();
    puts("1000 actual-source retained-slot/LRU/release cases and explicit stale-read/write failure cases passed (GL objects simulated)");
    return 0;
}
