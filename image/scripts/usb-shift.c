// Sample only the two Shift key states. UEFI can consume a key press before
// GRUB sees it. Check newly attached keyboards too, while the splash runs.
#include <fcntl.h>
#include <glob.h>
#include <linux/input.h>
#include <sys/ioctl.h>
#include <unistd.h>

static int held(void) {
    glob_t paths = {0};
    int shift = 0;
    if (glob("/dev/input/event*", GLOB_NOSORT, NULL, &paths) == 0) {
        for (size_t i = 0; i < paths.gl_pathc && !shift; ++i) {
            int fd = open(paths.gl_pathv[i], O_RDONLY | O_NONBLOCK | O_CLOEXEC);
            unsigned char keys[KEY_MAX / 8 + 1] = {0};
            if (fd < 0) continue;
            if (ioctl(fd, EVIOCGKEY(sizeof keys), keys) >= 0)
                shift = (keys[KEY_LEFTSHIFT/8] & (1u << (KEY_LEFTSHIFT%8))) ||
                        (keys[KEY_RIGHTSHIFT/8] & (1u << (KEY_RIGHTSHIFT%8)));
            close(fd);
        }
    }
    globfree(&paths);
    return shift;
}

int main(void) {
    for (int i = 0; i < 80; i++) {
        if (held()) return 0;
        usleep(50000);
    }
    return 1;
}
