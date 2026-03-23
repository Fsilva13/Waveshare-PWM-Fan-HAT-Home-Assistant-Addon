import logging
import socket
import time

from PIL import Image, ImageDraw, ImageFont

from . import PCA9685
from . import SSD1306

logger = logging.getLogger(__name__)


class PwmFanHat:
    def __init__(self):
        self.last_speed = 0
        self.last_temp = None
        self.cached_ip = None
        self.ip_last_update = 0
        self.ip_cache_duration = 60  # Cache IP for 60 seconds
        self.oled_shift_positions = ((0, 0), (1, 0), (1, 1), (0, 1))
        self.oled_shift_index = 0
        self.oled_shift_last_update = 0
        self.last_display_signature = None
        self.last_display_change = time.time()
        self._init_hardware()

    def _init_hardware(self):
        self.oled = SSD1306.SSD1306()
        self.oled.Init()
        self.oled.ClearBlack()

        self.pwm = PCA9685.PCA9685(0x40, debug=False)
        self.pwm.setPWMFreq(80)  # Set PWM frequency to 80 Hz
        self.pwm.setServoPulse(0, 100)

        # Create blank image for drawing.
        self.image1 = Image.new('1', (self.oled.width, self.oled.height), "WHITE")
        self.draw = ImageDraw.Draw(self.image1)
        self.font = ImageFont.load_default()

    @staticmethod
    def _get_hostname_ip():
        """Fallback IPv4 lookup when route-based probing is unavailable."""
        try:
            info = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET, socket.SOCK_DGRAM)
            for _, _, _, _, sockaddr in info:
                ip = sockaddr[0]
                if not ip.startswith("127."):
                    return ip
        except OSError:
            pass
        return None

    @staticmethod
    def get_ip():
        """Return the local IPv4 used for outbound traffic.

        The preferred probe uses UDP connect (no payload sent) against common
        public resolver IPs to select an interface. In isolated networks where
        no default route exists, fallback to hostname-based IPv4 resolution.
        """
        for target in (("8.8.8.8", 80), ("1.1.1.1", 80)):
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.settimeout(1.0)
                    s.connect(target)
                    return s.getsockname()[0]
            except OSError:
                continue

        hostname_ip = PwmFanHat._get_hostname_ip()
        if hostname_ip:
            return hostname_ip
        raise OSError("Unable to determine local IP address")

    def get_cached_ip(self):
        """Get IP address with caching to avoid excessive socket connections"""
        current_time = time.time()
        if self.cached_ip is None or (current_time - self.ip_last_update) > self.ip_cache_duration:
            try:
                self.cached_ip = self.get_ip()
                self.ip_last_update = current_time
            except Exception as exc:
                logger.warning("Failed to refresh IP address: %s", exc)
                self.ip_last_update = current_time
                if self.cached_ip is None:
                    self.cached_ip = "No IP"
        return self.cached_ip

    @staticmethod
    def get_temp():
        with open('/sys/class/thermal/thermal_zone0/temp', 'rt') as f:
            temp = int(f.read()) / 1000.0
        return temp

    def fan_off(self):
        self.pwm.setServoPulse(0, 0)

    def _get_shift_offset(self, oled_shift_enabled, oled_shift_interval):
        if not oled_shift_enabled or oled_shift_interval <= 0:
            return 0, 0

        now = time.time()
        if self.oled_shift_last_update == 0 or (now - self.oled_shift_last_update) >= oled_shift_interval:
            self.oled_shift_index = (self.oled_shift_index + 1) % len(self.oled_shift_positions)
            self.oled_shift_last_update = now
        return self.oled_shift_positions[self.oled_shift_index]

    def _render_oled_frame(self, rotate_oled):
        if rotate_oled:
            self.oled.ShowImage(self.oled.getbuffer(self.image1.rotate(180)))
        else:
            self.oled.ShowImage(self.oled.getbuffer(self.image1))

    def update_fan(self, fan_min_temp, fan_max_temp, delta_temp):
        """
        Updates the fan speed based on the current temperature.

        Args:
            fan_min_temp (float): The minimum temperature to start the fan.
            fan_max_temp (float): The maximum temperature for full fan speed.
            delta_temp (float): The minimum temperature change to trigger an update.

        Returns:
            tuple: The current temperature and fan speed percentage.
        """
        if fan_max_temp <= fan_min_temp:
            raise ValueError("fan_max_temp must be greater than fan_min_temp")

        temp = self.get_temp()
        # Only update speed if temp change exceeds delta_temp
        if self.last_temp is None or abs(temp - self.last_temp) >= delta_temp:
            if temp < fan_min_temp:
                speed = 0
            elif temp >= fan_max_temp:
                speed = 100
            else:
                speed = int(100 * (temp - fan_min_temp) / (fan_max_temp - fan_min_temp))
            self.pwm.setServoPulse(0, speed)
            self.last_speed = speed
            self.last_temp = temp
        else:
            speed = self.last_speed
        return temp, speed

    def update_oled(
            self,
            temp,
            speed,
            rotate_oled,
            display_mode="fan_status",
            oled_shift_enabled=False,
            oled_shift_interval=30,
            oled_blank_timeout=0,
    ):
        """
        Updates the OLED display with the current temperature and fan status or IP address.

        Args:
            temp (float): The current temperature in Celsius.
            speed (int): The current fan speed percentage.
            rotate_oled (bool): Whether to rotate the OLED display.
            display_mode (str): Display mode - 'fan_status' or 'ip_address'.
            oled_shift_enabled (bool): Whether to enable OLED shifting.
            oled_shift_interval (float): The time interval (in seconds) for OLED shifting.
            oled_blank_timeout (float): The time interval (in seconds) to blank the OLED after inactivity.
        """
        self.draw.rectangle((0, 0, self.oled.width, self.oled.height), fill=1)

        ip = None
        status = "ON" if speed > 0 else "OFF"
        if display_mode == "ip_address":
            ip = self.get_cached_ip()
            display_signature = (display_mode, int(temp), speed, ip)
        else:
            display_signature = (display_mode, int(temp), speed, status)

        now = time.time()
        if display_signature != self.last_display_signature:
            self.last_display_signature = display_signature
            self.last_display_change = now

        should_blank = oled_blank_timeout > 0 and (now - self.last_display_change) >= oled_blank_timeout
        if should_blank:
            self._render_oled_frame(rotate_oled)
            return

        shift_x, shift_y = self._get_shift_offset(oled_shift_enabled, oled_shift_interval)

        if display_mode == "ip_address":
            # Display IP Address mode
            # Row 1: Temp:XX (at x=0) and Fan:X% (at x=64)
            # Row 2: IP:xxx.xxx.xxx.xxx
            self.draw.text((0 + shift_x, 0 + shift_y), f"Temp:{temp:.0f}C", font=self.font, fill=0)
            self.draw.text((64 + shift_x, 0 + shift_y), f"Fan:{speed}%", font=self.font, fill=0)
            self.draw.text((0 + shift_x, 16 + shift_y), f"IP:{ip}", font=self.font, fill=0)
        else:
            # Display fan status mode (original behavior)
            self.draw.text((0 + shift_x, 0 + shift_y), "Temp(C):", font=self.font, fill=0)
            self.draw.text((70 + shift_x, 0 + shift_y), str(temp), font=self.font, fill=0)
            self.draw.text((0 + shift_x, 16 + shift_y), f"Fan: {speed}%", font=self.font, fill=0)
            self.draw.text((70 + shift_x, 16 + shift_y), f"Status: {status}", font=self.font, fill=0)

        self._render_oled_frame(rotate_oled)

    def update(
            self,
            fan_min_temp,
            fan_max_temp,
            delta_temp,
            update_interval,
            rotate_oled,
            display_mode="fan_status",
            oled_shift_enabled=False,
            oled_shift_interval=30,
            oled_blank_timeout=0,
    ):
        """
        Updates the fan speed and OLED display at regular intervals.

        Args:
            fan_min_temp (float): The minimum temperature to start the fan.
            fan_max_temp (float): The maximum temperature for full fan speed.
            delta_temp (float): The minimum temperature change to trigger an update.
            update_interval (float): The time interval (in seconds) between updates.
            rotate_oled (bool): Whether to rotate the OLED display.
            display_mode (str): Display mode - 'fan_status' or 'ip_address'.
            oled_shift_enabled (bool): Whether to enable OLED shifting.
            oled_shift_interval (float): The time interval (in seconds) for OLED shifting.
            oled_blank_timeout (float): The time interval (in seconds) to blank the OLED after inactivity.
        """
        temp, speed = self.update_fan(fan_min_temp, fan_max_temp, delta_temp)
        self.update_oled(
            temp=temp,
            speed=speed,
            rotate_oled=rotate_oled,
            display_mode=display_mode,
            oled_shift_enabled=oled_shift_enabled,
            oled_shift_interval=oled_shift_interval,
            oled_blank_timeout=oled_blank_timeout,
        )
        time.sleep(update_interval)
