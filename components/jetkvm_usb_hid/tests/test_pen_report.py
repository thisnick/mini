"""The pen in place of the absolute mouse, next to the relative mouse.

Compiles the production mouse and pen report functions against the report
queue model of test_two_mice_buttons.py, with a hover timer that fires only
when a scenario says so, then checks the reports that go to TinyUSB.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_two_mice_buttons import MODEL, PRODUCTION, function

PEN_MODEL = r'''
#define PEN_TIP 0x01U
#define PEN_BARREL 0x02U
#define PEN_IN_RANGE 0x04U
#define PEN_PRESSURE 512U
#define PEN_HOVER_US (INT64_C(1500) * 1000)
#define PEN_HOVER_RETRY_US (INT64_C(250) * 1000)
#define PEN_HOVER_RETRIES 4U
typedef struct __attribute__((packed)) {
    uint8_t flags;
    uint16_t x;
    uint16_t y;
    uint16_t pressure;
} pen_report_t;
static pen_report_t s_pen;
static int64_t s_pen_report_us;
static uint8_t s_pen_hover_retries;
static bool pen_on;
static bool pen_active(void) { return pen_on; }
typedef struct { void (*callback)(void *); const char *name; } esp_timer_create_args_t;
typedef int *esp_timer_handle_t;
static int timer;
static esp_timer_handle_t s_pen_hover_timer;
static void (*timer_callback)(void *);
static int64_t timer_after_us = -1;
static int64_t now_us;
static int64_t esp_timer_get_time(void) { return now_us; }
static esp_err_t esp_timer_create(const esp_timer_create_args_t *args,
                                  esp_timer_handle_t *handle)
{
    timer_callback = args->callback;
    *handle = &timer;
    return ESP_OK;
}
static esp_err_t esp_timer_stop(esp_timer_handle_t handle)
{
    (void)handle;
    timer_after_us = -1;
    return ESP_OK;
}
static esp_err_t esp_timer_start_once(esp_timer_handle_t handle, uint64_t us)
{
    (void)handle;
    timer_after_us = (int64_t)us;
    return ESP_OK;
}
static void report_deadline_start(report_deadline_t *deadline)
{
    deadline->unused = 0;
}
'''

PEN_PRODUCTION = (
    "queue_pen_locked",
    "pen_hover_retry",
    "pen_hover_ended",
    "pen_report",
    "pen_leave",
)

SCENARIOS = r'''
static void expect_pen(uint8_t flags, uint16_t x, uint16_t y)
{
    const pen_report_t want = {flags, x, y,
                               (flags & PEN_TIP) != 0U ? PEN_PRESSURE : 0U};
    assert(checked < sent_count);
    assert(sent[checked].instance == ABSOLUTE);
    assert(sent[checked].id == ABSOLUTE_REPORT_ID_POINTER);
    assert(sent[checked].size == sizeof(want));
    assert(memcmp(sent[checked].data, &want, sizeof(want)) == 0);
    checked++;
}

static void expect_relative(uint8_t buttons, int8_t x, int8_t y,
                            int8_t wheel_y, int8_t wheel_x)
{
    const relative_mouse_report_t want = {buttons, x, y, wheel_y, wheel_x};
    assert(checked < sent_count);
    assert(sent[checked].instance == RELATIVE);
    assert(sent[checked].id == 0U);
    assert(sent[checked].size == sizeof(want));
    assert(memcmp(sent[checked].data, &want, sizeof(want)) == 0);
    checked++;
}

static void expect_nothing_more(void)
{
    assert(checked == sent_count);
    assert(result_count == 0U);
}

static void start(bool relative)
{
    memset(&s_ctx, 0, sizeof(s_ctx));
    memset(&s_pen, 0, sizeof(s_pen));
    absolute_on = true;
    relative_on = relative;
    pen_on = true;
    sent_count = checked = result_count = 0U;
    timer_after_us = -1;
    now_us = 0;
}

static void hover_for(int64_t us)
{
    assert(timer_after_us >= 0 && us >= timer_after_us);
    now_us += us;
    timer_after_us = -1;
    timer_callback(NULL);
}

static void the_pen_hovers_touches_and_lifts(void)
{
    start(true);
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 0) == ESP_OK);
    expect_pen(PEN_IN_RANGE, 10, 20);
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 1) == ESP_OK);
    expect_pen(PEN_IN_RANGE | PEN_TIP, 10, 20);
    assert(timer_after_us < 0);
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 0) == ESP_OK);
    expect_pen(PEN_IN_RANGE, 10, 20);
    expect_pen(0, 10, 20);
    assert(jetkvm_usb_hid_absolute_mouse_report(30, 40, 2) == ESP_OK);
    expect_pen(PEN_IN_RANGE | PEN_BARREL, 30, 40);
    expect_nothing_more();
}

static void a_hover_ends_after_its_time(void)
{
    start(true);
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 0) == ESP_OK);
    expect_pen(PEN_IN_RANGE, 10, 20);
    hover_for(PEN_HOVER_US);
    expect_pen(0, 10, 20);

    assert(jetkvm_usb_hid_absolute_mouse_report(11, 20, 0) == ESP_OK);
    expect_pen(PEN_IN_RANGE, 11, 20);
    then(ESP_ERR_TIMEOUT);
    hover_for(PEN_HOVER_US);
    assert(timer_after_us == PEN_HOVER_RETRY_US);
    hover_for(PEN_HOVER_RETRY_US);
    expect_pen(0, 11, 20);
    expect_nothing_more();
}

static void the_pen_leaves_range_before_the_relative_mouse_moves(void)
{
    start(true);
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 0) == ESP_OK);
    expect_pen(PEN_IN_RANGE, 10, 20);
    assert(jetkvm_usb_hid_relative_mouse_report(5, -6, 1, 0, 0) == ESP_OK);
    expect_pen(0, 10, 20);
    expect_relative(1, 5, -6, 0, 0);
    assert(jetkvm_usb_hid_relative_mouse_report(1, 1, 0, 0, 0) == ESP_OK);
    expect_relative(0, 1, 1, 0, 0);

    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 1) == ESP_OK);
    expect_pen(PEN_IN_RANGE | PEN_TIP, 10, 20);
    assert(jetkvm_usb_hid_relative_mouse_report(1, 0, 0, 0, 0) == ESP_OK);
    expect_pen(0, 10, 20);
    expect_relative(0, 1, 0, 0, 0);
    assert(!s_ctx.absolute_pressed);
    assert(jetkvm_usb_hid_release_all() == ESP_OK);
    expect_nothing_more();
}

static void the_wheel_goes_to_the_relative_mouse_when_it_is_on(void)
{
    start(true);
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 1) == ESP_OK);
    expect_pen(PEN_IN_RANGE | PEN_TIP, 10, 20);
    assert(jetkvm_usb_hid_wheel_report(1, -1) == ESP_OK);
    expect_relative(0, 0, 0, 1, -1);
    assert(jetkvm_usb_hid_wheel_report(0, 0) == ESP_OK);
    expect_nothing_more();

    start(false);
    assert(jetkvm_usb_hid_wheel_report(1, -1) == ESP_OK);
    assert(sent_count == 1U && sent[0].instance == ABSOLUTE &&
           sent[0].id == ABSOLUTE_REPORT_ID_WHEEL);
}

static void release_all_lifts_a_pressed_pen(void)
{
    start(true);
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 1) == ESP_OK);
    expect_pen(PEN_IN_RANGE | PEN_TIP, 10, 20);
    assert(jetkvm_usb_hid_release_all() == ESP_OK);
    expect_pen(PEN_IN_RANGE, 10, 20);
    expect_pen(0, 10, 20);
    assert(jetkvm_usb_hid_release_all() == ESP_OK);
    expect_nothing_more();
}

int main(void)
{
    the_pen_hovers_touches_and_lifts();
    a_hover_ends_after_its_time();
    the_pen_leaves_range_before_the_relative_mouse_moves();
    the_wheel_goes_to_the_relative_mouse_when_it_is_on();
    release_all_lifts_a_pressed_pen();
    return 0;
}
'''


class PenReportTests(unittest.TestCase):
    def test_pen(self):
        source = Path(os.environ.get(
            "USB_HID_SOURCE",
            Path(__file__).parents[1] / "jetkvm_usb_hid.c")).read_text()
        names = PEN_PRODUCTION + PRODUCTION
        with tempfile.TemporaryDirectory() as temp:
            test_source = Path(temp) / "pen.c"
            test_source.write_text(
                MODEL.replace("uint8_t data[5];", "uint8_t data[7];") + PEN_MODEL + "".join(function(source, name) for name in names)
                + SCENARIOS)
            binary = Path(temp) / "pen"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-Wno-unused-function",
                            "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all",
                            str(test_source), "-o", str(binary)], check=True)
            result = subprocess.run([str(binary)], capture_output=True,
                                    text=True)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
