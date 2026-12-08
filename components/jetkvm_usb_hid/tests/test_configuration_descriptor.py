#!/usr/bin/env python3
"""Build the configuration descriptor of every USB device combination with at
most one mouse with the production descriptor builder and TinyUSB's macros,
then parse it. With the pen pointer type, only the absolute mouse's interface
protocol and report descriptor length change. The iPad's (hybrid) adds the
relative mouse after the absolute mouse, unless the camera would have no IN
endpoint."""
from itertools import product
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[3]
COMPONENT = ROOT / "components/jetkvm_usb_hid"
SOURCE = (COMPONENT / "jetkvm_usb_hid.c").read_text()
TINYUSB = ROOT / "managed_components/espressif__tinyusb/src"
DEVICES = ("keyboard", "absolute_mouse", "relative_mouse", "mass_storage",
           "audio", "microphone", "camera", "os_services")


def between(start, end):
    first = SOURCE.index(start)
    return SOURCE[first:SOURCE.index(end, first) + len(end)] + "\n"


def function(name):
    match = re.search(
        r"^(?:static )?[^\n]+\b" + name + r"\([^;]*?\)\s*\{", SOURCE, re.M
    )
    assert match, name
    end, depth = match.end(), 1
    while depth:
        depth += (SOURCE[end] == "{") - (SOURCE[end] == "}")
        end += 1
    return SOURCE[match.start():end] + "\n"


PREFIX = r"""
#include <stdio.h>
#include <stdlib.h>
#include "tusb_option.h"
#include "common/tusb_common.h"
#include "class/audio/audio.h"
#include "class/hid/hid.h"
#include "class/msc/msc.h"
#include "class/video/video.h"
#include "device/usbd.h"
#include "jetkvm_usb_hid.h"
#include "usb_audio_descriptor.h"
#include "usb_camera_descriptor.h"
#define CONFIG_TINYUSB_DESC_BCD_DEVICE 0x0100
static jetkvm_usb_hid_descriptor_configuration_t
compiled_default_descriptor_configuration(void)
{
    return (jetkvm_usb_hid_descriptor_configuration_t) {0};
}
static const char *default_serial_number(void) { return "SERIAL"; }
static jetkvm_usb_hid_pointer_type_t s_pointer_type;
"""

MAIN = r"""
static hid_descriptor_bank_t s_bank;

static void print_hex(const uint8_t *bytes, size_t length)
{
    putchar(' ');
    for (size_t i = 0; i < length; ++i) {
        printf("%02x", bytes[i]);
    }
}

int main(int argc, char **argv)
{
    for (int i = 1; i < argc; ++i) {
        /* "p" before the devices: the pen; "h": the iPad's hybrid. */
        const bool pen = argv[i][0] == 'p';
        const bool hybrid = argv[i][0] == 'h';
        s_pointer_type = pen ? JETKVM_USB_HID_POINTER_PEN :
                         hybrid ? JETKVM_USB_HID_POINTER_HYBRID :
                                  JETKVM_USB_HID_POINTER_MOUSE;
        const unsigned devices = (unsigned)atoi(argv[i] + (pen || hybrid));
        const jetkvm_usb_hid_descriptor_configuration_t configuration = {
            .vendor_id = 0x1d6b,
            .product_id = 0x0104,
            .serial_number = "",
            .manufacturer = "JetKVM",
            .product = "JetKVM",
            .configuration = "",
            .keyboard = devices & 1U,
            .absolute_mouse = devices & 2U,
            .relative_mouse = devices & 4U,
            .mass_storage = devices & 8U,
            .audio = devices & 16U,
            .microphone = devices & 32U,
            .camera = devices & 64U,
            .os_services = devices & 128U,
        };
        const esp_err_t error = build_descriptor_bank(&s_bank, &configuration);
        printf("%s%u %d", pen ? "p" : hybrid ? "h" : "", devices, error);
        if (error == ESP_OK) {
            print_hex(s_bank.full_speed_configuration, s_bank.configuration_length);
            print_hex(s_bank.high_speed_configuration, s_bank.configuration_length);
        }
        putchar('\n');
    }
    return 0;
}
"""

COMPAT = {
    "tusb_config.h": "#define CFG_TUSB_MCU OPT_MCU_NONE\n"
                     "#define CFG_TUSB_OS OPT_OS_NONE\n"
                     "#define CFG_TUD_ENABLED 1\n"
                     "#define TUP_DCD_ENDPOINT_MAX 16\n"
                     "#define CFG_TUD_ENDPOINT0_SIZE 64\n",
    "esp_err.h": "#pragma once\n"
                 "typedef int esp_err_t;\n"
                 "#define ESP_OK 0\n"
                 "#define ESP_FAIL -1\n"
                 "#define ESP_ERR_INVALID_ARG 0x102\n"
                 "#define ESP_ERR_INVALID_SIZE 0x104\n"
                 "#define ESP_ERR_NOT_SUPPORTED 0x106\n",
}


def descriptors(data):
    offset = 0
    while offset < len(data):
        length = data[offset]
        assert length >= 2 and offset + length <= len(data), offset
        yield data[offset:offset + length]
        offset += length


def check(name, data, high_speed):
    assert data[1] == 2 and data[2] | data[3] << 8 == len(data), name
    interfaces = []
    endpoints = []
    camera_endpoint = None
    camera_input_header = None
    functions = []
    current = None
    for descriptor in descriptors(data):
        kind = descriptor[1]
        if kind == 0x0B:
            functions.append((descriptor[2], descriptor[3], descriptor[4], []))
        elif kind == 0x04:
            current = descriptor
            number, alternate, klass = descriptor[2], descriptor[3], descriptor[5]
            if alternate == 0:
                interfaces.append(number)
                if functions and klass == functions[-1][2] and \
                        functions[-1][0] <= number:
                    functions[-1][3].append(number)
        elif kind == 0x05:
            address = descriptor[2]
            size = descriptor[4] | descriptor[5] << 8
            assert size <= (1024 if high_speed else 1023), (name, address, size)
            endpoints.append((address, current[5], current[6]))
            if current[5] == 0x0E and current[6] == 2:
                camera_endpoint = address
        elif kind == 0x24 and current[5] == 0x0E and current[6] == 2 and \
                descriptor[2] == 0x01:
            camera_input_header = descriptor[6]
    assert interfaces == list(range(data[4])), (name, interfaces, data[4])
    for first, count, klass, members in functions:
        assert members == list(range(first, first + count)), (name, first, count, members)
    in_class_functions = sum(len(members) for _, _, _, members in functions)
    assert in_class_functions == sum(1 for d in descriptors(data)
                                     if d[1] == 0x04 and d[3] == 0 and d[5] in (0x01, 0x0E)), name
    addresses = [address for address, _, _ in endpoints]
    assert len(addresses) == len(set(addresses)), (name, addresses)
    in_numbers = [address & 0x7F for address, _, _ in endpoints if address & 0x80]
    assert all(1 <= number <= 7 for number in in_numbers), (name, in_numbers)
    if camera_endpoint is not None:
        others = {address & 0x7F for address, klass, _ in endpoints
                  if address & 0x80 and klass != 0x0E}
        assert camera_endpoint == 0x80 | min(set(range(1, 8)) - others), (name, camera_endpoint, others)
        assert camera_input_header == camera_endpoint, name
    return camera_endpoint is not None, set(in_numbers)


with tempfile.TemporaryDirectory() as directory:
    path = Path(directory)
    for file, text in COMPAT.items():
        (path / file).write_text(text)
    production = (
        between("typedef enum {\n    HID_FUNCTION_KEYBOARD", "#define HID_HS_POLL_INTERVAL 4U")
        + between("static const uint8_t s_keyboard_report_descriptor[]", "} hid_descriptor_bank_t;")
        + "".join(function(name) for name in (
            "copy_usb_string", "descriptor_function_enabled",
            "descriptor_length_for_function", "append_hid_function_descriptor",
            "build_configuration_descriptor", "camera_in_endpoint",
            "layout_functions", "hybrid_wheel_mouse_fits",
            "build_descriptor_bank"))
    )
    (path / "test.c").write_text(PREFIX + production + MAIN)
    subprocess.run([
        "cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
        "-Wno-unused-function", "-Wno-missing-field-initializers",
        "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
        "-I" + str(path), "-I" + str(TINYUSB), "-I" + str(COMPONENT),
        "-I" + str(COMPONENT / "include"),
        str(path / "test.c"), "-o", str(path / "test"),
    ], check=True)
    valid = [i for i in range(256) if i & 6 != 6]
    run = subprocess.run([str(path / "test")] + [str(i) for i in valid],
                         check=True, capture_output=True, text=True)
    both_mice = subprocess.run(
        [str(path / "test")] + [str(i) for i in range(256) if i & 6 == 6],
        check=True, capture_output=True, text=True)
    pens = subprocess.run([str(path / "test")] + ["p" + str(i) for i in valid],
                          check=True, capture_output=True, text=True)
    hybrids = subprocess.run([str(path / "test")] + ["h" + str(i) for i in valid],
                             check=True, capture_output=True, text=True)

built = {}
configurations = {}
for line in run.stdout.splitlines():
    fields = line.split()
    devices, error = int(fields[0]), int(fields[1])
    name = "+".join(d for i, d in enumerate(DEVICES) if devices & 1 << i) or "wake"
    assert error == 0, (name, error)
    full, high = bytes.fromhex(fields[2]), bytes.fromhex(fields[3])
    camera, _ = check(name + " full speed", full, False)
    _, in_numbers = check(name + " high speed", high, True)
    assert camera == bool(devices & 64), name
    built[devices] = in_numbers
    configurations[devices] = (full, high)

pen_lengths = set()
for line in pens.stdout.splitlines():
    fields = line.split()
    devices, error = int(fields[0][1:]), int(fields[1])
    name = "pen " + str(devices)
    assert fields[0][0] == "p" and error == 0, (name, error)
    for mouse, pen in zip(configurations[devices], map(bytes.fromhex, fields[2:4])):
        changed = [(a, b) for a, b in zip(descriptors(mouse), descriptors(pen)) if a != b]
        assert len(mouse) == len(pen), name
        if not devices & 2:
            assert not changed, name
            continue
        # The absolute mouse's interface: protocol 2 (mouse) becomes 0, and
        # its HID descriptor gives the pen's report descriptor length.
        (interface, pen_interface), (hid, pen_hid) = changed
        assert interface[1] == 4 and interface[5] == 3, name
        assert interface[7] == 2 and pen_interface[7] == 0, name
        assert interface[:7] == pen_interface[:7] and interface[8:] == pen_interface[8:], name
        assert hid[1] == 0x21 and hid[:7] == pen_hid[:7], name
        pen_lengths.add(pen_hid[7] | pen_hid[8] << 8)
assert len(pen_lengths) == 1, pen_lengths



def hid_interfaces(data):
    """(protocol, report descriptor length, IN endpoint) of each HID
    interface, in order."""
    interfaces = []
    hid = False
    for descriptor in descriptors(data):
        kind = descriptor[1]
        if kind == 0x04:
            hid = descriptor[5] == 3 and descriptor[3] == 0
            if hid:
                interfaces.append([descriptor[7], None, None])
        elif hid and kind == 0x21:
            interfaces[-1][1] = descriptor[7] | descriptor[8] << 8
        elif hid and kind == 0x05 and descriptor[2] & 0x80:
            interfaces[-1][2] = descriptor[2]
    return [tuple(interface) for interface in interfaces]


def in_endpoints(devices):
    """The IN endpoints with the iPad's relative mouse: both mice, the wake
    device and the others but the camera and the speaker."""
    return 3 + sum(bool(devices & 1 << i) for i in (0, 3, 5, 7))


no_room = []
for line in hybrids.stdout.splitlines():
    fields = line.split()
    devices, error = int(fields[0][1:]), int(fields[1])
    name = "hybrid " + str(devices)
    assert fields[0][0] == "h" and error == 0, (name, error)
    full, high = map(bytes.fromhex, fields[2:4])
    for mouse, hybrid, high_speed in zip(configurations[devices], (full, high),
                                         (False, True)):
        _, in_numbers = check(name, hybrid, high_speed)
        if not devices & 2 or devices & 64 and in_endpoints(devices) > 6:
            assert hybrid == mouse, name
            continue
        # The relative mouse's interface, as in the relative mouse's
        # configuration, is added after the absolute mouse's.
        relative = hid_interfaces(configurations[devices & ~2 | 4][high_speed])
        (wheel_mouse,) = [interface for interface in relative
                          if interface[2] == 0x83]
        assert wheel_mouse[0] == 2, name
        assert hid_interfaces(hybrid) == sorted(
            hid_interfaces(mouse) + [wheel_mouse], key=lambda i: i[2]), name
        assert hybrid[4] == mouse[4] + 1, name
        assert len(hybrid) == len(mouse) + 9 + 9 + 7, name
        # IN endpoint 3, which the camera takes when it is free.
        assert 3 in in_numbers and len(in_numbers) == len(built[devices]) + 1, name
    if devices & 2 and devices & 64 and in_endpoints(devices) > 6:
        no_room.append(devices)
# The camera keeps its endpoint with the keyboard, mass storage, the
# microphone and OS Services, with the speaker or without it.
assert no_room == [1 | 2 | 8 | 32 | 64 | 128, 1 | 2 | 8 | 16 | 32 | 64 | 128], no_room

assert sorted(built) == valid
refused = [line.split() for line in both_mice.stdout.splitlines()]
assert len(refused) == 64 and all(fields == [fields[0], str(0x106)] for fields in refused), refused
assert max(len(numbers) for numbers in built.values()) == 7
print(f"Configuration descriptors: all {len(built)} combinations with at most "
      f"one mouse parse, the {len(refused)} with both are refused, and the pen "
      f"changes the absolute mouse's interface alone, and the iPad's hybrid adds the "
      f"relative mouse where the camera keeps an endpoint: PASS")
