"""Relative movement on the absolute mouse, and on the pen in its place, the
iPad pointer's buttons on the relative pointer report, and its wheel on the
relative mouse.

Compiles the production absolute and relative mouse report functions against a
model of the report queue, then checks the reports that go to TinyUSB.
"""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


def function(source, name):
    match = re.search(
        r"^(?:static )?esp_err_t " + name + r"\([^;]*?\)\s*\{", source, re.M)
    if not match:
        raise ValueError("Missing production function: " + name)
    depth = 1
    end = match.end()
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[match.start():end]


MODEL = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_ERR_NOT_SUPPORTED 0x106
#define ESP_ERR_TIMEOUT 0x107
#define JETKVM_USB_HID_INTERFACE_DISABLED UINT8_MAX
#define JETKVM_USB_HID_ABSOLUTE_MAX 32767
#define ABSOLUTE_MOVE_STEP 32
typedef int portMUX_TYPE;
static portMUX_TYPE s_state_lock;
static int lock_depth;
#define portENTER_CRITICAL(lock) ((void)(lock), ++lock_depth)
#define portEXIT_CRITICAL(lock) ((void)(lock), --lock_depth)
typedef enum {
    HID_FUNCTION_ABSOLUTE_MOUSE,
    HID_FUNCTION_RELATIVE_MOUSE,
} hid_function_t;
enum {
    ABSOLUTE_REPORT_ID_POINTER = 1,
    ABSOLUTE_REPORT_ID_WHEEL = 2,
    ABSOLUTE_REPORT_ID_RELATIVE = 3,
};
typedef struct { int unused; } report_deadline_t;
typedef struct __attribute__((packed)) {
    uint8_t buttons;
    uint16_t x;
    uint16_t y;
} absolute_pointer_report_t;
typedef struct __attribute__((packed)) {
    int8_t wheel_y;
    int8_t wheel_x;
} absolute_wheel_report_t;
typedef struct __attribute__((packed)) {
    uint8_t buttons;
    int8_t x;
    int8_t y;
} absolute_relative_report_t;
typedef struct __attribute__((packed)) {
    uint8_t buttons;
    int8_t x;
    int8_t y;
    int8_t wheel_y;
    int8_t wheel_x;
} relative_mouse_report_t;
static struct {
    absolute_pointer_report_t absolute_pointer;
    uint8_t absolute_relative_buttons;
    bool absolute_relative_active;
    uint8_t relative_buttons;
} s_ctx;
static int s_report_mutex[2];
static bool absolute_mouse_on = true;
/* The iPad mode's relative mouse, instance 1, which has the wheel. */
static bool wheel_mouse_on;
static bool hybrid_wheel_mouse_active(void) { return wheel_mouse_on; }
typedef struct {
    uint8_t instance;
    uint8_t id;
    uint8_t size;
    uint8_t data[7];
} sent_report_t;
static sent_report_t sent[48];
static unsigned sent_count;
static unsigned failures;
static void xSemaphoreGive(int mutex) { (void)mutex; }
static void record_error(esp_err_t error) { (void)error; }
static int32_t clamp_absolute_coordinate(int32_t coordinate)
{
    return coordinate;
}
static bool active_function_enabled(hid_function_t function)
{
    return function == HID_FUNCTION_ABSOLUTE_MOUSE ? absolute_mouse_on
                                                   : wheel_mouse_on;
}
static uint8_t active_instance_for_function(hid_function_t function)
{
    if (function == HID_FUNCTION_ABSOLUTE_MOUSE) {
        return absolute_mouse_on ? 0U : JETKVM_USB_HID_INTERFACE_DISABLED;
    }
    return wheel_mouse_on ? 1U : JETKVM_USB_HID_INTERFACE_DISABLED;
}
static esp_err_t lock_instance(uint8_t instance, report_deadline_t *deadline)
{
    (void)instance;
    (void)deadline;
    return ESP_OK;
}
static esp_err_t queue_report_locked(uint8_t instance, uint8_t report_id,
                                     const void *report, uint16_t size,
                                     const report_deadline_t *deadline)
{
    (void)deadline;
    if (failures) {
        failures--;
        return ESP_ERR_TIMEOUT;
    }
    assert(instance <= 1U && size <= sizeof(sent[0].data));
    assert(sent_count < sizeof(sent) / sizeof(sent[0]));
    assert(lock_depth == 0);
    sent[sent_count].instance = instance;
    sent[sent_count].id = report_id;
    sent[sent_count].size = (uint8_t)size;
    memcpy(sent[sent_count].data, report, size);
    sent_count++;
    return ESP_OK;
}
#define PEN_TIP 0x01U
#define PEN_BARREL 0x02U
#define PEN_IN_RANGE 0x04U
typedef struct __attribute__((packed)) {
    uint8_t flags;
    uint16_t x;
    uint16_t y;
    uint16_t pressure;
} pen_report_t;
static bool pen_on;
static pen_report_t s_pen;
static bool pen_active(void) { return pen_on; }
static bool hybrid_on;
static bool hybrid_active(void) { return hybrid_on; }
static void report_deadline_start(report_deadline_t *deadline)
{
    deadline->unused = 0;
}
static esp_err_t queue_pen_locked(uint8_t instance, uint8_t flags, uint16_t x,
                                  uint16_t y, const report_deadline_t *deadline)
{
    const pen_report_t report = {flags, x, y, flags & PEN_TIP ? 512U : 0U};
    const esp_err_t error = queue_report_locked(
        instance, ABSOLUTE_REPORT_ID_POINTER, &report, sizeof(report), deadline);
    if (error == ESP_OK) {
        s_pen = report;
    }
    return error;
}
/* The production pen_report also lifts a released pen and times its hover. */
static esp_err_t pen_report(uint8_t instance, uint8_t buttons, uint16_t x,
                            uint16_t y, const report_deadline_t *deadline)
{
    return queue_pen_locked(instance,
                            PEN_IN_RANGE | (buttons & (PEN_TIP | PEN_BARREL)),
                            x, y, deadline);
}
/* The production send_report takes the report mutex around the queue. */
static esp_err_t send_report(uint8_t instance, uint8_t report_id,
                             const void *report, uint16_t size)
{
    return queue_report_locked(instance, report_id, report, size, NULL);
}
esp_err_t jetkvm_usb_hid_relative_mouse_report(int8_t dx, int8_t dy,
                                               uint8_t buttons,
                                               int8_t wheel_y,
                                               int8_t wheel_x);
'''

SCENARIOS = r'''
static unsigned checked;

static void expect_pointer(uint8_t buttons, uint16_t x, uint16_t y)
{
    const absolute_pointer_report_t want = {buttons, x, y};
    assert(checked < sent_count);
    assert(sent[checked].instance == 0U);
    assert(sent[checked].id == ABSOLUTE_REPORT_ID_POINTER);
    assert(sent[checked].size == sizeof(want));
    assert(memcmp(sent[checked].data, &want, sizeof(want)) == 0);
    checked++;
}

static void expect_relative(uint8_t buttons, int8_t x, int8_t y)
{
    const absolute_relative_report_t want = {buttons, x, y};
    assert(checked < sent_count);
    assert(sent[checked].instance == 0U);
    assert(sent[checked].id == ABSOLUTE_REPORT_ID_RELATIVE);
    assert(sent[checked].size == sizeof(want));
    assert(memcmp(sent[checked].data, &want, sizeof(want)) == 0);
    checked++;
}

static void expect_wheel(int8_t wheel_y, int8_t wheel_x)
{
    const absolute_wheel_report_t want = {wheel_y, wheel_x};
    assert(checked < sent_count);
    assert(sent[checked].instance == 0U);
    assert(sent[checked].id == ABSOLUTE_REPORT_ID_WHEEL);
    assert(sent[checked].size == sizeof(want));
    assert(memcmp(sent[checked].data, &want, sizeof(want)) == 0);
    checked++;
}

/* The iPad mode's relative mouse: the wheel alone, with no buttons. */
static void expect_wheel_mouse(int8_t wheel_y, int8_t wheel_x)
{
    const relative_mouse_report_t want = {0, 0, 0, wheel_y, wheel_x};
    assert(checked < sent_count);
    assert(sent[checked].instance == 1U);
    assert(sent[checked].id == 0U);
    assert(sent[checked].size == sizeof(want));
    assert(memcmp(sent[checked].data, &want, sizeof(want)) == 0);
    checked++;
}

static void expect_pen(uint8_t flags, uint16_t x, uint16_t y)
{
    const pen_report_t want = {flags, x, y, flags & PEN_TIP ? 512U : 0U};
    assert(checked < sent_count);
    assert(sent[checked].instance == 0U);
    assert(sent[checked].id == ABSOLUTE_REPORT_ID_POINTER);
    assert(sent[checked].size == sizeof(want));
    assert(memcmp(sent[checked].data, &want, sizeof(want)) == 0);
    checked++;
}

/* The pen has the relative pointer too. It leaves range before the relative
 * pointer moves, and the relative buttons are released before it comes
 * back. */
static void pen(void)
{
    pen_on = true;
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 1) == ESP_OK);
    expect_pen(PEN_IN_RANGE | PEN_TIP, 10, 20);

    assert(jetkvm_usb_hid_relative_mouse_report(5, 5, 0, 0, 0) == ESP_OK);
    expect_pen(0, 10, 20);
    expect_relative(0, 5, 5);
    assert(s_ctx.absolute_pointer.buttons == 0U);

    assert(jetkvm_usb_hid_absolute_mouse_report(30, 40, 0) == ESP_OK);
    expect_pen(PEN_IN_RANGE, 30, 40);

    assert(jetkvm_usb_hid_relative_mouse_report(1, 1, 2, 0, 0) == ESP_OK);
    expect_pen(0, 30, 40);
    expect_relative(2, 1, 1);

    /* Out of range already: only the relative report. */
    assert(jetkvm_usb_hid_relative_mouse_report(1, 0, 2, 0, 0) == ESP_OK);
    expect_relative(2, 1, 0);

    assert(jetkvm_usb_hid_absolute_mouse_report(50, 60, 2) == ESP_OK);
    expect_relative(0, 0, 0);
    expect_pen(PEN_IN_RANGE | PEN_BARREL, 50, 60);
    assert(checked == sent_count);
    pen_on = false;
}

/* The iPad pointer: the position without buttons, then the buttons on the
 * relative pointer report, after it on the same endpoint. Its relative mouse
 * has only the wheel. */
static void hybrid(void)
{
    hybrid_on = true;
    wheel_mouse_on = true;
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 1) == ESP_OK);
    expect_pointer(0, 10, 20);
    expect_relative(1, 0, 0);

    assert(jetkvm_usb_hid_absolute_mouse_report(11, 21, 1) == ESP_OK);
    expect_pointer(0, 11, 21);

    assert(jetkvm_usb_hid_mouse_move(1, 0) == ESP_OK);
    expect_pointer(0, 43, 21);

    assert(jetkvm_usb_hid_relative_mouse_report(2, 2, 1, 0, 0) == ESP_OK);
    expect_relative(1, 2, 2);

    assert(jetkvm_usb_hid_absolute_mouse_report(12, 22, 0) == ESP_OK);
    expect_pointer(0, 12, 22);
    expect_relative(0, 0, 0);

    assert(jetkvm_usb_hid_absolute_mouse_report(13, 23, 3) == ESP_OK);
    expect_pointer(0, 13, 23);
    expect_relative(3, 0, 0);

    /* Without the position, a press waits and a release goes out. */
    failures = 1;
    assert(jetkvm_usb_hid_absolute_mouse_report(14, 24, 5) == ESP_ERR_TIMEOUT);
    expect_relative(1, 0, 0);
    failures = 1;
    assert(jetkvm_usb_hid_absolute_mouse_report(14, 24, 5) == ESP_ERR_TIMEOUT);
    assert(checked == sent_count);

    assert(jetkvm_usb_hid_absolute_mouse_report(15, 25, 0) == ESP_OK);
    expect_pointer(0, 15, 25);
    expect_relative(0, 0, 0);

    /* The wheel goes on the relative mouse, with its buttons up, and a
     * button held on the absolute mouse stays held there. */
    assert(jetkvm_usb_hid_absolute_wheel_report(-3, 0) == ESP_OK);
    expect_wheel_mouse(-3, 0);
    assert(jetkvm_usb_hid_absolute_mouse_report(16, 26, 1) == ESP_OK);
    expect_pointer(0, 16, 26);
    expect_relative(1, 0, 0);
    assert(jetkvm_usb_hid_absolute_wheel_report(2, -1) == ESP_OK);
    expect_wheel_mouse(2, -1);
    assert(jetkvm_usb_hid_absolute_wheel_report(0, 0) == ESP_OK);
    assert(jetkvm_usb_hid_absolute_mouse_report(16, 26, 0) == ESP_OK);
    expect_pointer(0, 16, 26);
    expect_relative(0, 0, 0);

    /* Without the relative mouse (no endpoint beside the camera's), the
     * wheel has the absolute mouse's report. */
    wheel_mouse_on = false;
    assert(jetkvm_usb_hid_absolute_wheel_report(-1, 0) == ESP_OK);
    expect_wheel(-1, 0);
    assert(jetkvm_usb_hid_relative_mouse_report(1, 1, 0, 0, 0) == ESP_OK);
    expect_relative(0, 1, 1);
    assert(checked == sent_count);
    hybrid_on = false;
}

int main(void)
{
    assert(jetkvm_usb_hid_absolute_mouse_report(100, 200, 1) == ESP_OK);
    expect_pointer(1, 100, 200);

    assert(jetkvm_usb_hid_relative_mouse_report(5, -6, 0xe2, 0, 0) == ESP_OK);
    expect_pointer(0, 100, 200);
    expect_relative(2, 5, -6);

    assert(jetkvm_usb_hid_relative_mouse_report(1, 1, 2, 0, 0) == ESP_OK);
    expect_relative(2, 1, 1);

    assert(jetkvm_usb_hid_mouse_move(1, -1) == ESP_OK);
    expect_relative(2, 1, -1);

    assert(jetkvm_usb_hid_absolute_mouse_report(300, 400, 0) == ESP_OK);
    expect_relative(0, 0, 0);
    expect_pointer(0, 300, 400);

    assert(jetkvm_usb_hid_absolute_mouse_report(300, 401, 0) == ESP_OK);
    expect_pointer(0, 300, 401);

    assert(jetkvm_usb_hid_mouse_move(1, 0) == ESP_OK);
    expect_pointer(0, 332, 401);

    /* The absolute mouse's wheel has a report of its own. */
    assert(jetkvm_usb_hid_absolute_wheel_report(-3, 1) == ESP_OK);
    expect_wheel(-3, 1);
    assert(checked == sent_count);

    pen();
    hybrid();

    absolute_mouse_on = false;
    assert(jetkvm_usb_hid_relative_mouse_report(1, 1, 0, 0, 0)
           == ESP_ERR_NOT_SUPPORTED);
    assert(checked == sent_count);
    return 0;
}
'''


class AbsoluteRelativeReportTests(unittest.TestCase):
    def test_relative_movement_on_the_absolute_mouse(self):
        source = Path(os.environ.get(
            "USB_HID_SOURCE",
            Path(__file__).parents[1] / "jetkvm_usb_hid.c")).read_text()
        with tempfile.TemporaryDirectory() as temp:
            test_source = Path(temp) / "relative.c"
            test_source.write_text(
                MODEL
                + function(source, "release_absolute_relative_buttons_locked")
                + function(source, "pen_leave_locked")
                + function(source, "hybrid_buttons_locked")
                + function(source, "jetkvm_usb_hid_absolute_mouse_report")
                + function(source, "absolute_relative_report")
                + function(source, "jetkvm_usb_hid_mouse_move")
                + function(source, "jetkvm_usb_hid_relative_mouse_report")
                + function(source, "jetkvm_usb_hid_absolute_wheel_report")
                + SCENARIOS)
            binary = Path(temp) / "relative"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            str(test_source), "-o", str(binary)], check=True)
            result = subprocess.run([str(binary)], capture_output=True,
                                    text=True)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
