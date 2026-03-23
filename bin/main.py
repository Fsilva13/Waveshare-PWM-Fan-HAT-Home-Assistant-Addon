import json
import os
import sys
import time

from PIL import ImageFont

libdir = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), 'lib')
if os.path.exists(libdir):
    sys.path.append(libdir)

import logging

# Wait for I2C to be ready
max_retries = 10
retry_delay = 2

for attempt in range(max_retries):
    if os.path.exists('/dev/i2c-1') or os.path.exists('/dev/i2c-0'):
        break
    if attempt < max_retries - 1:
        logging.info(f"Waiting for I2C device... (attempt {attempt + 1}/{max_retries})")
        time.sleep(retry_delay)
else:
    logging.error("I2C device not found after waiting. Please ensure I2C is enabled.")
    sys.exit(1)

from waveshare_pwm_fan_hat import PwmFanHat

logging.basicConfig(level=logging.INFO)
font = ImageFont.load_default()
# font = ImageFont.truetype(dir_path+'/Courier_New.ttf',13)

options_file = open("/data/options.json", "r")
config = json.load(options_file)
fan_min_temp = config["fan_min_temp"]
fan_max_temp = config["fan_max_temp"]
delta_temp = config["delta_temp"]
update_interval = config["update_interval"]
rotate_oled = config["rotate_oled"]
display_mode = config.get("display_mode", "fan_status")
oled_shift_enabled = config.get("oled_shift_enabled", False)
oled_shift_interval = config.get("oled_shift_interval", 30)
oled_blank_timeout = config.get("oled_blank_timeout", 0)
options_file.close()

if fan_max_temp <= fan_min_temp:
    logging.error("Invalid configuration: fan_max_temp must be greater than fan_min_temp")
    sys.exit(1)

if oled_shift_interval <= 0:
    logging.error("Invalid configuration: oled_shift_interval must be greater than 0")
    sys.exit(1)

if oled_blank_timeout < 0:
    logging.error("Invalid configuration: oled_blank_timeout cannot be negative")
    sys.exit(1)

pfh = PwmFanHat.PwmFanHat()

while True:
    pfh.update(
        fan_min_temp=fan_min_temp,
        fan_max_temp=fan_max_temp,
        delta_temp=delta_temp,
        update_interval=update_interval,
        rotate_oled=rotate_oled,
        display_mode=display_mode,
        oled_shift_enabled=oled_shift_enabled,
        oled_shift_interval=oled_shift_interval,
        oled_blank_timeout=oled_blank_timeout,
    )
