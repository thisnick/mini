"""The iPad mode: the absolute mouse's position with the relative mouse's
buttons and wheel.

Compiles the production mouse report functions against the report queue model
of test_two_mice_buttons.py, then checks the reports that go to TinyUSB.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_two_mice_buttons import MODEL, NO_PEN, PRODUCTION, function

SCENARIOS = r'''
static void expect_absolute(uint8_t buttons, uint16_t x, uint16_t y)
{
    const absolute_pointer_report_t want = {buttons, x, y};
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
    absolute_on = true;
    relative_on = relative;
    s_pointer_type = JETKVM_USB_HID_POINTER_HYBRID;
    sent_count = checked = result_count = 0U;
}

static void a_click_is_at_its_position(void)
{
    start(true);
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 0) == ESP_OK);
    expect_absolute(0, 10, 20);
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 1) == ESP_OK);
    expect_absolute(0, 10, 20);
    expect_relative(1, 0, 0, 0, 0);
    assert(jetkvm_usb_hid_absolute_mouse_report(30, 40, 1) == ESP_OK);
    expect_absolute(0, 30, 40);
    assert(jetkvm_usb_hid_absolute_mouse_report(30, 40, 0) == ESP_OK);
    expect_absolute(0, 30, 40);
    expect_relative(0, 0, 0, 0, 0);
    assert(jetkvm_usb_hid_absolute_mouse_report(31, 40, 0) == ESP_OK);
    expect_absolute(0, 31, 40);
    expect_nothing_more();
}

static void a_press_waits_for_its_position(void)
{
    start(true);
    then(ESP_ERR_TIMEOUT);
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 1) == ESP_ERR_TIMEOUT);
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 1) == ESP_OK);
    expect_absolute(0, 10, 20);
    expect_relative(1, 0, 0, 0, 0);

    then(ESP_ERR_TIMEOUT);
    assert(jetkvm_usb_hid_absolute_mouse_report(11, 20, 0) == ESP_ERR_TIMEOUT);
    expect_relative(0, 0, 0, 0, 0);
    expect_nothing_more();
}

static void a_release_that_timed_out_is_sent_again(void)
{
    start(true);
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 1) == ESP_OK);
    expect_absolute(0, 10, 20);
    expect_relative(1, 0, 0, 0, 0);
    then(ESP_OK);
    then(ESP_ERR_TIMEOUT);
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 0) == ESP_ERR_TIMEOUT);
    expect_absolute(0, 10, 20);
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 0) == ESP_OK);
    expect_absolute(0, 10, 20);
    expect_relative(0, 0, 0, 0, 0);
    expect_nothing_more();
}

static void the_wheel_goes_to_the_relative_mouse(void)
{
    start(true);
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 1) == ESP_OK);
    expect_absolute(0, 10, 20);
    expect_relative(1, 0, 0, 0, 0);
    assert(jetkvm_usb_hid_wheel_report(-2, 1) == ESP_OK);
    expect_relative(1, 0, 0, -2, 1);
    assert(jetkvm_usb_hid_release_all() == ESP_OK);
    expect_relative(0, 0, 0, 0, 0);
    expect_nothing_more();
}

static void the_jiggler_moves_the_absolute_mouse(void)
{
    start(true);
    assert(jetkvm_usb_hid_absolute_mouse_report(1000, 1000, 1) == ESP_OK);
    expect_absolute(0, 1000, 1000);
    expect_relative(1, 0, 0, 0, 0);
    assert(jetkvm_usb_hid_mouse_move(2, 3) == ESP_OK);
    expect_absolute(0, 1064, 1096);
    assert(jetkvm_usb_hid_mouse_move(-127, -127) == ESP_OK);
    expect_absolute(0, 0, 0);
    expect_nothing_more();
}

static void without_the_relative_mouse_the_absolute_mouse_clicks(void)
{
    start(false);
    assert(jetkvm_usb_hid_absolute_mouse_report(10, 20, 1) == ESP_OK);
    expect_absolute(1, 10, 20);
    assert(jetkvm_usb_hid_wheel_report(1, 0) == ESP_OK);
    assert(sent_count == 2U && sent[1].instance == ABSOLUTE &&
           sent[1].id == ABSOLUTE_REPORT_ID_WHEEL);
}

int main(void)
{
    a_click_is_at_its_position();
    a_press_waits_for_its_position();
    a_release_that_timed_out_is_sent_again();
    the_wheel_goes_to_the_relative_mouse();
    the_jiggler_moves_the_absolute_mouse();
    without_the_relative_mouse_the_absolute_mouse_clicks();
    return 0;
}
'''


class HybridReportTests(unittest.TestCase):
    def test_hybrid(self):
        source = Path(os.environ.get(
            "USB_HID_SOURCE",
            Path(__file__).parents[1] / "jetkvm_usb_hid.c")).read_text()
        with tempfile.TemporaryDirectory() as temp:
            test_source = Path(temp) / "hybrid.c"
            test_source.write_text(
                MODEL + NO_PEN
                + "".join(function(source, name) for name in PRODUCTION)
                + SCENARIOS)
            binary = Path(temp) / "hybrid"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all",
                            str(test_source), "-o", str(binary)], check=True)
            result = subprocess.run([str(binary)], capture_output=True,
                                    text=True)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
