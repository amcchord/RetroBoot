// SPDX-License-Identifier: GPL-2.0-or-later
// Real iptsd parser, contact finder, stale release and uinput encoder.
// Link-time substitutes keep the test away from host input devices.
#include <apps/daemon/daemon.hpp>
#include <cassert>
#include <cstdlib>
#include <cstring>
#include <thread>

extern "C" {
#include "touch.h"
}

using iptsd::apps::daemon::Daemon;
using iptsd::core::DeviceInfo;

static int sink = -1;
static std::vector<input_event> events;

extern "C" int __wrap_open64(const char *name, int, ...)
{
	assert(std::strcmp(name, "/dev/uinput") == 0);
	sink = dup(STDERR_FILENO);
	assert(sink >= 0);
	return sink;
}

extern "C" int __wrap_ioctl(int fd, unsigned long, ...)
{
	assert(fd == sink);
	return 0;
}

extern "C" ssize_t __wrap_write(int fd, const void *data, size_t n)
{
	assert(fd == sink && n == sizeof(input_event));
	events.push_back(*static_cast<const input_event *>(data));
	return static_cast<ssize_t>(n);
}

// Little-endian synthetic input. Put the heatmap *before* the dimensions,
// as on this EDS2 panel. A short tap can have just one non-empty frame.
static std::vector<u8> report(int x, int y = 22)
{
	const bool map = x >= 0;
	std::vector<u8> b(map ? 4300 : 212);
	auto word = [&](size_t pos, unsigned v) {
		b[pos] = static_cast<u8>(v);
		b[pos + 1] = static_cast<u8>(v >> 8);
	};
	b[0] = map ? 12 : 8;
	word(3, map ? 4194 : 126);
	size_t i = 10;
	if (map) {
		word(i, 4072);
		b[i + 5] = 1;
		word(i + 12, 4056);
		for (int r = 0; r < 52; r++)
			for (int c = 0; c < 78; c++) {
				const double d = std::hypot(r - y, c - x);
				b[i + 16 + static_cast<size_t>(78 * r + c)] =
					static_cast<u8>(180 - (x ? 160 * std::exp(-d * d / 2) : 0));
			}
		i += 4072;
	}
	word(i, map ? 115 : 119);
	b[i + 5] = 0xff;
	i += 7;
	auto field = [&](u8 type, unsigned size) {
		b[i] = type;
		b[i + 1] = 8;
		word(i + 2, size);
		i += 4 + size;
	};
	field(0, 8);
	b[i + 4] = 52;
	b[i + 5] = 78;
	b[i + 7] = 51;
	b[i + 9] = 77;
	field(3, 8);
	b[i + 4] = 9;
	field(4, 40);
	field(0xff, map ? 36 : 40);
	return b;
}

// Firmware contact list inside report 8. The bounding rectangle uses
// sensor cells and the two center coordinates are IEEE binary32.
static std::vector<u8> compact(float x = -1, float y = 22)
{
	auto data = report(-1);
	const bool pressed = x != -1;
	data[3] = pressed ? 146 : 126;
	data[10] = data[3] - 7;
	size_t i = 85;
	auto record = [&](u8 type, u8 n) {
		data[i] = type;
		data[i + 1] = 8;
		data[i + 2] = n;
		i += n + 4;
	};
	record(6, 4);
	record(7, 4);
	record(0x32, 8);
	record(0x12, pressed ? 24 : 4);
	if (pressed) {
		data[117] = 1;
		std::memcpy(&data[121], &x, sizeof(x));
		std::memcpy(&data[125], &y, sizeof(y));
		data[129] = data[131] = static_cast<u8>(x);
		data[130] = data[132] = static_cast<u8>(y);
	}
	record(0xff, 4);
	assert(i == static_cast<size_t>(data[3]) + 3);
	return data;
}

static bool down;
static unsigned starts, ends;
static int xpos;
static rb_gesture gesture;
static unsigned presses, releases;
static uint64_t now_ms;

static void button_event(void *, int button, bool pressed)
{
	assert(button == 0);
	if (pressed)
		presses++;
	else
		releases++;
}

static void check(bool expected)
{
	// One slot. Convert its tracking and position changes to the same
	// down/motion/up calls used for the local panel and guest.
	const bool previous = down;
	bool button = down, saw_position = false;
	for (auto ev : events) {
		if (ev.type == EV_ABS && ev.code == ABS_MT_TRACKING_ID) {
			bool pressed = ev.value >= 0;
			starts += pressed && !down;
			ends += !pressed && down;
			down = pressed;
		}
		if (ev.type == EV_ABS && ev.code == ABS_MT_POSITION_X) {
			saw_position = true;
			xpos = ev.value;
		}
		if (ev.type == EV_KEY && ev.code == BTN_TOUCH)
			button = ev.value;
		if (ev.type == EV_SYN && ev.code == SYN_REPORT)
			assert(button == down);
	}
	events.clear();
	assert(down == expected && button == expected);
	assert(saw_position == expected);
	now_ms += 10;
	rb_gesture_tick(&gesture, now_ms);
	const double x = xpos * 2496.0 / 9600;
	if (down && !previous)
		rb_gesture_down(&gesture, 0, x, 700, now_ms);
	else if (down)
		rb_gesture_motion(&gesture, 0, x, 700, now_ms);
	else if (previous)
		rb_gesture_up(&gesture, 0, now_ms);
}

int main()
{
	const rb_gesture_cb callbacks {nullptr, button_event, nullptr, nullptr};
	rb_gesture_init(&gesture, &callbacks, nullptr);
	rb_gesture_configure(&gesture, true, 24, 0x045e, 0x0984);
	iptsd::core::Config config;
	config.width = 31.7;
	config.height = 21.1;
	config.stylus_disable = true;
	DeviceInfo info;
	info.vendor = 0x045e;
	info.product = 0x0984;
	info.meta.emplace();
	info.meta->rows = 52;
	info.meta->columns = 78;

	auto tap = report(25), lift = report(0), noise = report(-1);
	{
		Daemon d(config, info);
		for (unsigned pass = 1; pass <= 2; pass++) {
			if (pass == 2) {
				now_ms += 31000;
				if (std::getenv("RB_IPTS_REAL_PAUSE"))
					std::this_thread::sleep_for(31s);
			}

			for (int i = 0; i < 10; i++) {
				auto p = report(i % 2 ? 25 : 50);
				d.process(p);
				check(true);
				d.process(lift);
				check(false);
				now_ms += RB_TOUCH_TAP_RELEASE_MS;
				assert(rb_gesture_tick(&gesture, now_ms) == -1);
			}

			for (int drag = 0; drag < 3; drag++) {
				for (int x = 15; x <= 40; x++) {
					int prev = xpos;
					auto p = report(x);
					d.process(p);
					check(true);
					if (x > 16)
						assert(xpos > prev);
				}

				// A stationary finger keeps the drag active past 120 ms.
				auto hold = report(40);
				for (int i = 0; i < 20; i++) {
					std::this_thread::sleep_for(10ms);
					assert(d.touch_timeout() > 0);
					d.process(hold);
					check(true);
					assert(gesture.st == RB_G_DRAG && gesture.held[0]);
				}

				if (drag == 2) {
					// Metadata cannot keep a missing finger alive.
					for (int i = 0; i < 20; i++) {
						std::this_thread::sleep_for(10ms);
						d.process(noise);
						d.touch_timeout();
					}
				} else {
					d.process(lift);
				}
				check(false);
				assert(!gesture.held[0] && gesture.ndown == 0);
			}
			assert(starts == 13 * pass && starts == ends);
			assert(presses == starts && releases == ends);
		}
		for (int i = 0; i < 770; i++)
			d.process(noise);
		assert(events.empty());

		// Only real positions may start the next interaction.
		d.process(tap);
		check(true);
		std::this_thread::sleep_for(140ms);
		assert(d.touch_timeout() == -1);
		check(false);
		assert(starts == 27 && ends == 27);
		now_ms += RB_TOUCH_TAP_RELEASE_MS;
		assert(rb_gesture_tick(&gesture, now_ms) == -1);
		assert(presses == starts && releases == ends);
	}

	{
		Daemon d(config, info);
		auto short_tap = compact(25), short_up = compact();
		for (unsigned i = 0; i < 10; i++) {
			d.process(short_tap);
			check(true);
			d.process(short_up);
			d.process(short_up);
			check(false);
			now_ms += RB_TOUCH_TAP_RELEASE_MS;
			rb_gesture_tick(&gesture, now_ms);
		}
		// One empty scan in the middle of a press must not click twice.
		const auto before_bounce = starts;
		d.process(short_tap);
		check(true);
		d.process(short_up);
		assert(events.empty() && down && d.touch_timeout() > 0);
		d.process(short_tap);
		check(true);
		assert(starts == before_bounce + 1);
		d.process(short_up);
		std::this_thread::sleep_for(25ms);
		assert(d.touch_timeout() == -1);
		check(false);
		now_ms += RB_TOUCH_TAP_RELEASE_MS;
		rb_gesture_tick(&gesture, now_ms);

		// A settling finger can drift over the presenter's drag threshold
		// just before lift. It still needs the normal timed tap.
		d.process(short_tap);
		check(true);
		const int initial = xpos;
		auto settling = compact(26.25f);
		d.process(settling);
		check(true);
		assert(xpos == initial && gesture.st == RB_G_PENDING);
		d.process(short_up);
		d.process(short_up);
		check(false);
		assert(gesture.held[0]);
		now_ms += RB_TOUCH_TAP_RELEASE_MS;
		rb_gesture_tick(&gesture, now_ms);
		assert(!gesture.held[0]);

		// Optional fields and longer telemetry precede the same contact.
		for (int extra : {4, 12}) {
			auto frame = short_tap;
			frame[3] += static_cast<u8>(extra);
			frame[10] += static_cast<u8>(extra);
			const size_t at = extra == 4 ? 113 : 29;
			std::memmove(&frame[at + extra], &frame[at], 149 - at);
			if (extra == 4) {
				frame[103] = 12;
			} else {
				frame[29] = 2;
			}
			d.process(frame);
			check(true);
			d.process(short_up);
			d.process(short_up);
			check(false);
			now_ms += RB_TOUCH_TAP_RELEASE_MS;
			rb_gesture_tick(&gesture, now_ms);
		}

		for (unsigned mode = 0; mode < 3; mode++) {
			auto before = starts;
			for (int x = 10; x <= 60; ++x) {
				const bool full = (mode == 1 && x < 30) || (mode == 2 && x >= 30);
				auto frame = full ? report(x) : compact(static_cast<float>(x));
				d.process(frame);
				check(true);
				assert(std::abs(xpos - 9600 * (x == 11 ? 10 : x) / 77) <= 2);
				if (x > 15)
					assert(gesture.held[0]);
			}
			d.process(short_up);
			d.process(short_up);
			check(false);
			assert(!gesture.held[0] && starts == before + 1 && starts == ends);
		}
		assert(presses == starts && releases == ends);
		for (int pos : {0, 33, 113, 114, 117, 141}) {
			auto bad = short_tap;
			bad.at(static_cast<size_t>(pos)) ^= 1;
			d.process(bad);
			assert(events.empty());
		}
		for (float bad_x : {78.0f, NAN, INFINITY}) {
			auto bad = short_tap;
			std::memcpy(&bad[121], &bad_x, sizeof(bad_x));
			d.process(bad);
			assert(events.empty());
		}
	}
	puts("PASS: compact taps, drags, both handoffs and invalid records");

	// Without reliable metadata wait for dimensions in the stream.
	for (int rows : {0, 51}) {
		auto unknown = info;
		if (rows)
			unknown.meta->rows = static_cast<u8>(rows);
		else
			unknown.meta.reset();
		Daemon d(config, unknown);
		d.process(tap);
		check(false);
		d.process(tap);
		check(true);
		d.process(lift);
		check(false);
	}

	// Other hardware continues to use the stream's dimensions.
	info.product = 0x0985;
	Daemon other(config, info);
	other.process(tap);
	check(false);
	other.process(tap);
	check(true);
	assert(other.touch_timeout() == -1);
	other.process(lift);
	check(false);
	auto foreign = compact(30);
	other.process(foreign);
	assert(events.empty());
	puts("PASS: 20 taps, 6 drags, pause, hold, lost lifts, scan return, device scope");
}
