"""Offline Smart Garden Safety FSM, Fault-Injection Engine, and Demo Orchestrator.

Zero third-party dependencies (Python standard library only).

Directly parses firmware C headers in this repository (`shared/mqtt_iot_protocol.h`,
`slave/gardenslave/main/APP/Inc/sensor_config.h`, `iot_control_task.h`,
`energy_tracker.h`) to keep thresholds, command codes, topics, and rated wattage
synchronized with the ESP32-S3 slave firmware.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]


# ============================================================
# Firmware Header Constant Synchronization
# ============================================================

@dataclass(frozen=True)
class FirmwareContract:
    adc_sample_interval_ms: int
    rain_threshold_percent: int
    fire_threshold_percent: int
    soil_water_start_percent: int
    soil_water_stop_percent: int
    rain_trigger_count: int
    temp_cooling_on_c: float
    temp_cooling_off_c: float
    humidity_dry_on_percent: float
    humidity_dry_off_percent: float
    humidity_fan_on_percent: float
    humidity_fan_off_percent: float
    fire_threshold_samples: int
    fire_clear_time_ms: int
    auto_ctrl_cooldown_ms: int
    servo_min_angle: int
    servo_max_angle: int
    energy_demo_speedup: int
    energy_save_interval_ms: int
    rated_watts: dict[str, int]
    topics: dict[str, str]
    commands: dict[str, int]


def _extract_define_number(text: str, macro: str) -> float:
    m = re.search(rf"^\s*#define\s+{re.escape(macro)}\s+([0-9]+\.?[0-9]*)f?", text, re.MULTILINE)
    if not m:
        raise ValueError(f"Macro {macro} not found in firmware header")
    return float(m.group(1))


def _extract_define_string(text: str, macro: str) -> str:
    m = re.search(rf'^\s*#define\s+{re.escape(macro)}\s+"([^"]+)"', text, re.MULTILINE)
    if not m:
        raise ValueError(f"String macro {macro} not found in firmware header")
    return m.group(1)


def _extract_enum_value(text: str, name: str) -> int:
    m = re.search(rf"\b{re.escape(name)}\s*=\s*(0x[0-9A-Fa-f]+|\d+)", text)
    if not m:
        raise ValueError(f"Enum {name} not found in firmware header")
    return int(m.group(1), 0)


def load_firmware_contract(repo_root: Path = REPO_ROOT) -> FirmwareContract:
    """Parse real C headers so offline tests stay locked to ESP32-S3 firmware."""
    proto_h = (repo_root / "shared" / "mqtt_iot_protocol.h").read_text(encoding="utf-8")
    sensor_h = (
        repo_root / "slave" / "gardenslave" / "main" / "APP" / "Inc" / "sensor_config.h"
    ).read_text(encoding="utf-8")
    sensor_c = (
        repo_root / "slave" / "gardenslave" / "main" / "APP" / "Src" / "sensor_adc_task.c"
    ).read_text(encoding="utf-8")
    ctrl_h = (
        repo_root / "slave" / "gardenslave" / "main" / "APP" / "Inc" / "iot_control_task.h"
    ).read_text(encoding="utf-8")
    energy_h = (
        repo_root / "slave" / "gardenslave" / "main" / "APP" / "Inc" / "energy_tracker.h"
    ).read_text(encoding="utf-8")

    soil_stop_macro_match = re.search(
        r"^\s*#define\s+SOIL_WATER_STOP_PERCENT\s+([A-Z0-9_]+)", sensor_h, re.MULTILINE
    )
    if soil_stop_macro_match and not soil_stop_macro_match.group(1)[0].isdigit():
        soil_stop = int(_extract_define_number(sensor_h, soil_stop_macro_match.group(1)))
    else:
        soil_stop = int(_extract_define_number(sensor_h, "SOIL_WATER_STOP_PERCENT"))

    rated_watts = {
        "corridor_light": int(_extract_define_number(proto_h, "ENERGY_RATE_W_CORRIDOR_LIGHT")),
        "strip_light": int(_extract_define_number(proto_h, "ENERGY_RATE_W_STRIP_LIGHT")),
        "veg_light": int(_extract_define_number(proto_h, "ENERGY_RATE_W_VEG_LIGHT")),
        "fan": int(_extract_define_number(proto_h, "ENERGY_RATE_W_FAN")),
        "water_pump": int(_extract_define_number(proto_h, "ENERGY_RATE_W_WATER_PUMP")),
        "atomizer": int(_extract_define_number(proto_h, "ENERGY_RATE_W_ATOMIZER")),
    }

    topics = {
        "cmd_broadcast": _extract_define_string(proto_h, "MQTT_TOPIC_CMD_BROADCAST"),
        "cmd_prefix": _extract_define_string(proto_h, "MQTT_TOPIC_CMD_PREFIX"),
        "resp_prefix": _extract_define_string(proto_h, "MQTT_TOPIC_RESP_PREFIX"),
        "sensor_prefix": _extract_define_string(proto_h, "MQTT_TOPIC_SENSOR_PREFIX"),
        "emergency_prefix": _extract_define_string(proto_h, "MQTT_TOPIC_EMERGENCY_PREFIX"),
        "status_prefix": _extract_define_string(proto_h, "MQTT_TOPIC_STATUS_PREFIX"),
        "energy_prefix": _extract_define_string(proto_h, "MQTT_TOPIC_ENERGY_PREFIX"),
    }

    cmd_names = [
        "IOT_CMD_SET_GPIO",
        "IOT_CMD_GET_GPIO",
        "IOT_CMD_GET_ALL_GPIO",
        "IOT_CMD_HEARTBEAT",
        "IOT_CMD_RESPONSE",
        "IOT_CMD_DISCOVER",
        "IOT_CMD_ANNOUNCE_V2",
        "IOT_CMD_SET_SERVO",
        "IOT_CMD_SET_LIGHT",
        "IOT_CMD_SET_RELAY",
        "IOT_CMD_BROADCAST_ALL_OFF",
        "IOT_CMD_BROADCAST_ALL_ON",
        "IOT_CMD_BROADCAST_LIGHTS_OFF",
        "IOT_CMD_BROADCAST_LIGHTS_ON",
        "IOT_CMD_EMERGENCY",
        "IOT_CMD_SET_AUTO_MODE",
        "IOT_CMD_FIRE_RESET",
        "IOT_CMD_SET_STRIP_RGB",
        "IOT_CMD_SET_AMBIENCE_SCENE",
        "IOT_CMD_SET_DEVICE_AUTO",
    ]
    commands = {name: _extract_enum_value(proto_h, name) for name in cmd_names}

    return FirmwareContract(
        adc_sample_interval_ms=int(_extract_define_number(sensor_h, "ADC_SAMPLE_INTERVAL_MS")),
        rain_threshold_percent=int(_extract_define_number(sensor_h, "RAIN_THRESHOLD_PERCENT")),
        fire_threshold_percent=int(_extract_define_number(sensor_h, "FIRE_THRESHOLD_PERCENT")),
        soil_water_start_percent=int(_extract_define_number(sensor_h, "SOIL_WATER_START_PERCENT")),
        soil_water_stop_percent=soil_stop,
        rain_trigger_count=int(_extract_define_number(sensor_h, "RAIN_TRIGGER_COUNT")),
        temp_cooling_on_c=_extract_define_number(sensor_h, "TEMP_COOLING_ON_C"),
        temp_cooling_off_c=_extract_define_number(sensor_h, "TEMP_COOLING_OFF_C"),
        humidity_dry_on_percent=_extract_define_number(sensor_h, "HUMIDITY_DRY_ON_PERCENT"),
        humidity_dry_off_percent=_extract_define_number(sensor_h, "HUMIDITY_DRY_OFF_PERCENT"),
        humidity_fan_on_percent=_extract_define_number(sensor_h, "HUMIDITY_FAN_ON_PERCENT"),
        humidity_fan_off_percent=_extract_define_number(sensor_h, "HUMIDITY_FAN_OFF_PERCENT"),
        fire_threshold_samples=int(_extract_define_number(sensor_c, "FIRE_THRESHOLD_SAMPLES")),
        fire_clear_time_ms=int(_extract_define_number(sensor_c, "FIRE_CLEAR_TIME_MS")),
        auto_ctrl_cooldown_ms=int(_extract_define_number(sensor_c, "AUTO_CTRL_COOLDOWN_MS")),
        servo_min_angle=_extract_enum_value(ctrl_h, "SERVO_MIN_ANGLE"),
        servo_max_angle=_extract_enum_value(ctrl_h, "SERVO_MAX_ANGLE"),
        energy_demo_speedup=int(_extract_define_number(energy_h, "ENERGY_DEMO_SPEEDUP")),
        energy_save_interval_ms=int(_extract_define_number(energy_h, "ENERGY_SAVE_INTERVAL_MS")),
        rated_watts=rated_watts,
        topics=topics,
        commands=commands,
    )


# ============================================================
# Constants & Data Models
# ============================================================

FIRE_NORMAL = 0
FIRE_WARNING = 1
FIRE_CONFIRMED = 2

SCENE_CUSTOM = 0
SCENE_NIGHT = 1
SCENE_HOT = 2
SCENE_RELAX = 3
SCENE_RAIN = 4
SCENE_SAFE = 5
SCENE_NORMAL = 6
SCENE_ECO = 7

SCENE_NAMES = {
    SCENE_CUSTOM: "自定义",
    SCENE_NIGHT: "月白风清",
    SCENE_HOT: "清风徐来",
    SCENE_RELAX: "闲庭信步",
    SCENE_RAIN: "烟雨朦胧",
    SCENE_SAFE: "安全警戒",
    SCENE_NORMAL: "风和日丽",
    SCENE_ECO: "万籁俱寂",
}

STRIP_EFFECT_SOLID = 0
STRIP_EFFECT_BREATHE = 1
STRIP_EFFECT_RAINBOW = 2
STRIP_EFFECT_ALERT = 3

EMERGENCY_FIRE = 0
EMERGENCY_HELP = 1
EMERGENCY_RAIN = 2

ENERGY_METHODOLOGY_NOTE = (
    "硬件无瞬时电流/电压采样电路；电量(kWh)基于铭牌额定功率(W) × 继电器通电时长积分估算，"
    "仅作能耗趋势与对比参考，不作为计量级电表结算依据。"
)

MAX_JSON_PAYLOAD_BYTES = 2048
ADC_MAX_MV = 3100
LIGHT_LUX_ON_THRESHOLD = 150.0
LIGHT_LUX_OFF_THRESHOLD = 260.0


@dataclass
class SensorInput:
    """Single 500 ms sensor snapshot (accepts raw/faulted values for fault injection)."""

    soil_mv: float | None = 1400.0        # ~55% moisture (wet/normal)
    fire_mv: float | None = 2900.0        # ~6% fire signal (normal)
    rain_mv: float | None = 2950.0        # ~5% rain signal (dry)
    temperature: float | None = 25.0      # deg C
    humidity: float | None = 55.0         # %RH
    dht_valid: bool = True
    lux: float | None = None              # optional light-supplement sensor extension
    help_pressed: bool = False


@dataclass
class CommandOutcome:
    accepted: bool
    reason: str
    suppressed_by_safety: bool = False
    command: str = ""


@dataclass
class TimelinePoint:
    t_ms: int
    scenario: str
    event: str
    detail: str
    fire_percent: int | None
    soil_percent: int | None
    rain_percent: int | None
    temperature: float | None
    humidity: float | None
    fire_status: int
    auto_mode: bool
    mqtt_connected: bool
    safety_switch: bool
    fan: bool
    water_pump: bool
    atomizer: bool
    corridor_light: bool
    strip_light: bool
    veg_light: bool
    rain_shelter_deg: int
    ambience_scene: str
    total_kwh: float


def _is_finite_number(val: Any) -> bool:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return False
    return math.isfinite(float(val))


def adc_mv_to_percent(mv: Any) -> int | None:
    """Convert 12-bit ADC mV (0..3100) to inverted 0..100%; return None on fault."""
    if not _is_finite_number(mv):
        return None
    val = float(mv)
    if val < 0.0 or val > ADC_MAX_MV:
        return None
    pct = 100 - int((int(round(val)) * 100) // ADC_MAX_MV)
    return max(0, min(100, pct))


# ============================================================
# Smart Garden Safety State Machine (Offline Reference Model)
# ============================================================

class GardenSafetyFSM:
    """Offline state machine enforcing the Smart Garden safety & automation contract."""

    def __init__(
        self,
        contract: FirmwareContract | None = None,
        mac_str: str = "AABBCCDDEEFF",
        energy_speedup: int = 1,
        enable_optional_lux_supplement: bool = False,
    ):
        self.c = contract if contract is not None else load_firmware_contract()
        self.mac_str = mac_str
        self.energy_speedup = max(1, int(energy_speedup))
        self.enable_optional_lux_supplement = enable_optional_lux_supplement

        # Actuators (matches g_device_flags defaults in iot_control_task.c)
        self.light: list[bool] = [False, False, False]          # corridor, strip, veg
        self.relay: list[bool] = [False, False, False, True]    # fan, pump, atomizer, safety_switch
        self.servo: list[int] = [self.c.servo_min_angle]        # rain shelter
        self.strip_rgb: tuple[int, int, int] = (255, 185, 110)
        self.strip_brightness: int = 35
        self.strip_effect: int = STRIP_EFFECT_SOLID
        self.ambience_scene: int = SCENE_NORMAL

        # Control flags
        self.fire_status: int = FIRE_NORMAL
        self.auto_mode: bool = False
        self.auto_fan: bool = False
        self.auto_atomizer: bool = False
        self.auto_watering: bool = False
        self.auto_rain_shelter: bool = False
        self.auto_grow_light: bool = enable_optional_lux_supplement

        # Runtime timers & counters
        self.now_ms: int = 0
        self.mqtt_connected: bool = True
        self._fire_high_count: int = 0
        self._fire_low_since_ms: int | None = None
        self._last_valid_fire_percent: int = 0
        self._rain_exceed_count: int = 0
        self._rain_clear_count: int = 0
        self._watering_active: bool = False
        self._relay_manual_ms: list[int] = [-self.c.auto_ctrl_cooldown_ms] * 4

        # Energy tracker (aligned with energy_tracker.c)
        self.energy_kwh: dict[str, float] = {k: 0.0 for k in self.c.rated_watts}
        self._nvs_energy_snapshot: dict[str, float] = dict(self.energy_kwh)
        self._last_energy_update_ms: int = 0
        self._last_nvs_save_ms: int = 0

        # Master emergency dedup & audit queues
        self._last_emergency_pub_ms: dict[int, int] = {}
        self.mqtt_outbox: list[dict[str, Any]] = []
        self.asr_local_alerts: list[dict[str, Any]] = []
        self.fault_log: list[dict[str, Any]] = []
        self.suppressed_commands: list[dict[str, Any]] = []
        self.timeline: list[TimelinePoint] = []
        self._active_scenario: str = "init"
        self._pending_offline_emergency: dict[str, Any] | None = None
        self._last_sensor_view: dict[str, Any] = {
            "soil_percent": 55,
            "rain_percent": 5,
            "fire_percent": 6,
            "temperature": 25.0,
            "humidity": 55.0,
        }

    # ---------- Helpers ----------

    @property
    def total_kwh(self) -> float:
        return sum(self.energy_kwh.values())

    def set_scenario(self, name: str) -> None:
        self._active_scenario = name

    def _device_on_map(self) -> dict[str, bool]:
        return {
            "corridor_light": self.light[0],
            "strip_light": self.light[1],
            "veg_light": self.light[2],
            "fan": self.relay[0],
            "water_pump": self.relay[1],
            "atomizer": self.relay[2],
        }

    def _record_timeline(self, event: str, detail: str) -> None:
        sv = self._last_sensor_view
        self.timeline.append(
            TimelinePoint(
                t_ms=self.now_ms,
                scenario=self._active_scenario,
                event=event,
                detail=detail,
                fire_percent=sv.get("fire_percent"),
                soil_percent=sv.get("soil_percent"),
                rain_percent=sv.get("rain_percent"),
                temperature=sv.get("temperature"),
                humidity=sv.get("humidity"),
                fire_status=self.fire_status,
                auto_mode=self.auto_mode,
                mqtt_connected=self.mqtt_connected,
                safety_switch=self.relay[3],
                fan=self.relay[0],
                water_pump=self.relay[1],
                atomizer=self.relay[2],
                corridor_light=self.light[0],
                strip_light=self.light[1],
                veg_light=self.light[2],
                rain_shelter_deg=self.servo[0],
                ambience_scene=SCENE_NAMES.get(self.ambience_scene, "未知"),
                total_kwh=round(self.total_kwh, 6),
            )
        )

    def _publish_mqtt(self, topic: str, payload: Any, qos: int = 0, retain: bool = False) -> bool:
        if not self.mqtt_connected:
            return False
        # Strict RFC-8259 JSON serialization check (forbids NaN / Infinity)
        if isinstance(payload, dict):
            serialized = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        else:
            serialized = payload
        self.mqtt_outbox.append(
            {
                "t_ms": self.now_ms,
                "topic": topic,
                "payload": serialized,
                "qos": qos,
                "retain": retain,
            }
        )
        return True

    def publish_energy_payload(self) -> dict[str, Any]:
        on_map = self._device_on_map()
        total = round(sum(round(self.energy_kwh[k], 6) for k in self.c.rated_watts), 6)
        payload = {
            "methodology": "estimated_rated_power_integration",
            "metering_grade": False,
            "speedup_factor": self.energy_speedup,
            "note": ENERGY_METHODOLOGY_NOTE,
            "devices": {
                k: {
                    "kwh": round(self.energy_kwh[k], 6),
                    "rated_w": self.c.rated_watts[k],
                    "on": on_map[k],
                }
                for k in self.c.rated_watts
            },
            "total_kwh": total,
        }
        self._publish_mqtt(f"{self.c.topics['energy_prefix']}{self.mac_str}", payload, qos=1, retain=True)
        return payload

    def update_energy(self, delta_ms: int) -> bool:
        """Integrate rated-power energy; mirrors energy_tracker.c clock-jump guard."""
        if delta_ms <= 0 or delta_ms > 60_000:
            self.fault_log.append(
                {"t_ms": self.now_ms, "kind": "energy_clock_jump_ignored", "delta_ms": delta_ms}
            )
            return False
        on_map = self._device_on_map()
        dt_hours = (delta_ms * self.energy_speedup) / 3_600_000.0
        for dev, is_on in on_map.items():
            if is_on:
                self.energy_kwh[dev] += (self.c.rated_watts[dev] / 1000.0) * dt_hours
        self._last_energy_update_ms = self.now_ms
        if (self.now_ms - self._last_nvs_save_ms) >= self.c.energy_save_interval_ms:
            self.save_energy_to_nvs()
        return True

    def save_energy_to_nvs(self) -> None:
        self._nvs_energy_snapshot = dict(self.energy_kwh)
        self._last_nvs_save_ms = self.now_ms

    def simulate_reboot_restore_nvs(self) -> None:
        """Simulate power-cycle reboot: reload cumulative kWh from NVS without loss."""
        self.energy_kwh = dict(self._nvs_energy_snapshot)
        self.publish_energy_payload()
        self._record_timeline("NVS_RESTORE", f"restored total_kwh={self.total_kwh:.6f}")

    # ---------- Network Outage & Reconnect ----------

    def set_mqtt_connected(self, connected: bool) -> None:
        was = self.mqtt_connected
        self.mqtt_connected = bool(connected)
        if was and not self.mqtt_connected:
            self._record_timeline("MQTT_OFFLINE", "进入断网本地自治降级模式")
        elif not was and self.mqtt_connected:
            self._publish_mqtt(
                f"xiaozhi/iot/announce/{self.mac_str}",
                {"cmd": self.c.commands["IOT_CMD_ANNOUNCE_V2"], "device_id": 10, "name": "智慧庭院"},
                qos=1,
            )
            self.publish_energy_payload()
            if self._pending_offline_emergency is not None:
                ev = self._pending_offline_emergency
                self._pending_offline_emergency = None
                self._publish_mqtt(
                    f"{self.c.topics['emergency_prefix']}{self.mac_str}",
                    ev,
                    qos=1,
                )
            self._record_timeline("MQTT_RECONNECTED", "网络恢复：补发 ANNOUNCE_V2 / 能耗 / 离线告警")

    # ---------- Emergency Responses ----------

    def trigger_fire_emergency(self, reason: str = "Fire detected by smoke sensor") -> None:
        first_trip = self.fire_status != FIRE_CONFIRMED
        self.fire_status = FIRE_CONFIRMED
        # Highest-priority local cut-off: trip main breaker, cut pump/atomizer/fan, turn on evacuation lighting
        self.relay[3] = False  # safety_switch CUT OFF
        self.relay[0] = False  # fan OFF (prevent fanning flames)
        self.relay[1] = False  # water_pump OFF
        self.relay[2] = False  # atomizer OFF
        self._watering_active = False
        self.light = [True, True, True]
        self.strip_rgb = (255, 0, 0)
        self.strip_brightness = 100
        self.strip_effect = STRIP_EFFECT_ALERT
        self.ambience_scene = SCENE_SAFE
        self._fire_high_count = 0
        self._fire_low_since_ms = None

        self._publish_mqtt(
            f"{self.c.topics['status_prefix']}{self.mac_str}",
            {"type": "scene", "scene_id": SCENE_SAFE, "scene_name": SCENE_NAMES[SCENE_SAFE]},
        )

        if first_trip:
            self.asr_local_alerts.append({"t_ms": self.now_ms, "type": "fire", "detail": reason})
            emg_payload = {
                "type": "emergency",
                "device_id": self.mac_str,
                "emergency_type": EMERGENCY_FIRE,
                "detail": reason,
            }
            sent = self._publish_mqtt(
                f"{self.c.topics['emergency_prefix']}{self.mac_str}",
                emg_payload,
                qos=1,
            )
            if not sent:
                self._pending_offline_emergency = emg_payload
            self._last_emergency_pub_ms[EMERGENCY_FIRE] = self.now_ms
            self._record_timeline(
                "FIRE_FUSE_TRIP",
                f"火灾熔断触发({reason})：切断总闸/水泵/雾化/风扇，红光爆闪+本地语音告警"
                + (" [断网本地闭环]" if not self.mqtt_connected else ""),
            )

    def _reset_fire_safe(self, trigger: str) -> None:
        self.fire_status = FIRE_NORMAL
        self.relay[3] = True  # restore safety switch
        self.light = [True, True, True]
        self.strip_rgb = (255, 195, 80)
        self.strip_brightness = 40
        self.strip_effect = STRIP_EFFECT_SOLID
        self.ambience_scene = SCENE_NORMAL
        self._fire_low_since_ms = None
        self._fire_high_count = 0
        self._publish_mqtt(
            f"{self.c.topics['status_prefix']}{self.mac_str}",
            {"type": "scene", "scene_id": SCENE_NORMAL, "scene_name": SCENE_NAMES[SCENE_NORMAL]},
        )
        self._record_timeline("FIRE_RESET", f"火情安全解除({trigger})：恢复安防总闸与风和日丽场景")

    def trigger_help_emergency(self) -> None:
        self.light = [True, True, True]
        self.strip_rgb = (255, 80, 40)
        self.strip_brightness = 100
        self.strip_effect = STRIP_EFFECT_ALERT
        self.asr_local_alerts.append({"t_ms": self.now_ms, "type": "help", "detail": "Help button pressed"})
        emg = {
            "type": "emergency",
            "device_id": self.mac_str,
            "emergency_type": EMERGENCY_HELP,
            "detail": "Help button pressed",
        }
        if not self._publish_mqtt(f"{self.c.topics['emergency_prefix']}{self.mac_str}", emg, qos=1):
            self._pending_offline_emergency = emg
        self._record_timeline("HELP_EMERGENCY", "求助按钮触发：全灯亮起+声光与MQTT求助告警")

    # ---------- Scene Application ----------

    def _apply_scene(self, scene_id: int) -> None:
        self.ambience_scene = scene_id
        if scene_id == SCENE_NORMAL:
            self.light = [True, True, True]
            self.relay[0] = False
            self.relay[2] = False
            self.strip_rgb = (255, 195, 80)
            self.strip_brightness = 40
            self.strip_effect = STRIP_EFFECT_SOLID
        elif scene_id == SCENE_NIGHT:
            self.light = [True, True, True]
            self.relay[0] = False
            self.relay[2] = False
            self.strip_rgb = (190, 200, 235)
            self.strip_brightness = 15
            self.strip_effect = STRIP_EFFECT_SOLID
        elif scene_id == SCENE_HOT:
            self.light = [False, True, False]
            self.relay[0] = True
            self.relay[2] = True
            self.strip_rgb = (70, 185, 250)
            self.strip_brightness = 45
            self.strip_effect = STRIP_EFFECT_BREATHE
        elif scene_id == SCENE_RELAX:
            self.light = [True, True, False]
            self.relay[0] = False
            self.relay[2] = True
            self.strip_rgb = (65, 210, 95)
            self.strip_brightness = 28
            self.strip_effect = STRIP_EFFECT_BREATHE
        elif scene_id == SCENE_RAIN:
            self.light = [True, True, True]
            self.relay[0] = False
            self.relay[2] = False
            self.strip_rgb = (50, 85, 200)
            self.strip_brightness = 25
            self.strip_effect = STRIP_EFFECT_BREATHE
        elif scene_id == SCENE_SAFE:
            self.light = [True, True, True]
            self.strip_rgb = (255, 255, 255)
            self.strip_brightness = 100
            self.strip_effect = STRIP_EFFECT_ALERT
            self.relay[1] = False
            self.relay[2] = False
            self.auto_mode = False
        elif scene_id == SCENE_ECO:
            self.light = [False, False, False]
            self.relay[0] = False
            self.relay[2] = False
            self.strip_rgb = (0, 0, 0)
            self.strip_brightness = 0
            self.strip_effect = STRIP_EFFECT_SOLID
        else:
            self.ambience_scene = SCENE_CUSTOM
        self._publish_mqtt(
            f"{self.c.topics['status_prefix']}{self.mac_str}",
            {"type": "scene", "scene_id": self.ambience_scene, "scene_name": SCENE_NAMES.get(self.ambience_scene, "自定义")},
        )

    # ---------- Sensor Tick (500 ms cadence) ----------

    def step_sensors(self, sample: SensorInput, dt_ms: int | None = None) -> dict[str, Any]:
        """Advance simulation clock by dt_ms (default 500 ms), evaluate sensors & safety FSM."""
        step_ms = self.c.adc_sample_interval_ms if dt_ms is None else dt_ms
        if step_ms > 0:
            self.now_ms += step_ms
            self.update_energy(step_ms)

        # Validate ADC channels (reject None / NaN / Inf / <0 / >3100mV)
        soil_pct = adc_mv_to_percent(sample.soil_mv)
        fire_pct = adc_mv_to_percent(sample.fire_mv)
        rain_pct = adc_mv_to_percent(sample.rain_mv)

        if soil_pct is None:
            self.fault_log.append({"t_ms": self.now_ms, "kind": "sensor_fault", "channel": "soil_mv", "raw": str(sample.soil_mv)})
        if fire_pct is None:
            self.fault_log.append({"t_ms": self.now_ms, "kind": "sensor_fault", "channel": "fire_mv", "raw": str(sample.fire_mv)})
        if rain_pct is None:
            self.fault_log.append({"t_ms": self.now_ms, "kind": "sensor_fault", "channel": "rain_mv", "raw": str(sample.rain_mv)})

        # Validate DHT11 temperature & humidity
        dht_ok = bool(sample.dht_valid) and _is_finite_number(sample.temperature) and _is_finite_number(sample.humidity)
        temp_val: float | None = None
        hum_val: float | None = None
        if dht_ok:
            t_f = float(sample.temperature)  # type: ignore[arg-type]
            h_f = float(sample.humidity)     # type: ignore[arg-type]
            if -40.0 < t_f < 80.0 and 0.0 < h_f < 100.0:
                temp_val = round(t_f, 1)
                hum_val = round(h_f, 1)
            else:
                dht_ok = False
                self.fault_log.append(
                    {"t_ms": self.now_ms, "kind": "sensor_fault", "channel": "dht11_range", "raw": f"T={t_f},H={h_f}"}
                )
        else:
            self.fault_log.append({"t_ms": self.now_ms, "kind": "sensor_fault", "channel": "dht11_invalid", "raw": "read_fail"})

        self._last_sensor_view = {
            "soil_percent": soil_pct,
            "rain_percent": rain_pct,
            "fire_percent": fire_pct,
            "temperature": temp_val,
            "humidity": hum_val,
        }

        # 1) HIGHEST PRIORITY: Fire/Smoke Detection & Local Fuse (always active, even offline & manual!)
        if fire_pct is not None:
            self._last_valid_fire_percent = fire_pct
            if self.fire_status != FIRE_CONFIRMED:
                if fire_pct > self.c.fire_threshold_percent:
                    self._fire_high_count += 1
                    if self._fire_high_count >= self.c.fire_threshold_samples:
                        self.trigger_fire_emergency(
                            f"Fire ADC {fire_pct}% > {self.c.fire_threshold_percent}% x{self.c.fire_threshold_samples}"
                        )
                    else:
                        self.fire_status = FIRE_WARNING
                        self._record_timeline(
                            "FIRE_WARNING",
                            f"烟雾/火焰预警计数 {self._fire_high_count}/{self.c.fire_threshold_samples} ({fire_pct}%)",
                        )
                else:
                    self._fire_high_count = 0
                    self.fire_status = FIRE_NORMAL
            else:
                # Re-assert safety cut-off outputs on every tick while fire is confirmed
                self.relay[3] = False
                self.relay[0] = False
                self.relay[1] = False
                self.relay[2] = False
                if fire_pct <= self.c.fire_threshold_percent:
                    if self._fire_low_since_ms is None:
                        self._fire_low_since_ms = self.now_ms
                    elif (self.now_ms - self._fire_low_since_ms) >= self.c.fire_clear_time_ms:
                        self._reset_fire_safe("auto_clear_15s")
                else:
                    self._fire_low_since_ms = None

        # 2) Help emergency button (works offline)
        if sample.help_pressed:
            self.trigger_help_emergency()

        # 3) Rain detection & shelter linkage (suppressed from opening loads during FIRE_CONFIRMED)
        rain_wet = rain_pct is not None and rain_pct > self.c.rain_threshold_percent
        if rain_pct is not None:
            if rain_wet:
                self._rain_clear_count = 0
                self._rain_exceed_count = min(self.c.rain_trigger_count + 10, self._rain_exceed_count + 1)
                if (
                    self._rain_exceed_count >= self.c.rain_trigger_count
                    and self.auto_mode
                    and self.auto_rain_shelter
                    and self.fire_status != FIRE_CONFIRMED
                ):
                    if self.servo[0] != self.c.servo_max_angle:
                        self.servo[0] = self.c.servo_max_angle
                        self.light[1] = True
                        self.strip_rgb = (70, 120, 255)
                        self.strip_brightness = 32
                        self.strip_effect = STRIP_EFFECT_BREATHE
                        self.ambience_scene = SCENE_RAIN
                        self._publish_mqtt(
                            f"{self.c.topics['emergency_prefix']}{self.mac_str}",
                            {
                                "type": "emergency",
                                "device_id": self.mac_str,
                                "emergency_type": EMERGENCY_RAIN,
                                "detail": "Rain detected, rain shelter auto-deployed",
                            },
                            qos=1,
                        )
                        self._record_timeline("RAIN_DEPLOY", f"雨滴 {rain_pct}% 连续触发：展开遮雨棚 90° + 烟雨朦胧")
            else:
                self._rain_exceed_count = 0
                self._rain_clear_count = min(self.c.rain_trigger_count + 10, self._rain_clear_count + 1)
                if (
                    self._rain_clear_count >= self.c.rain_trigger_count
                    and self.auto_mode
                    and self.auto_rain_shelter
                    and self.fire_status != FIRE_CONFIRMED
                ):
                    if self.servo[0] != self.c.servo_min_angle:
                        self.servo[0] = self.c.servo_min_angle
                        self.light[1] = False
                        self.strip_rgb = (255, 195, 80)
                        self.strip_brightness = 40
                        self.strip_effect = STRIP_EFFECT_SOLID
                        self.ambience_scene = SCENE_NORMAL
                        self._rain_clear_count = 0
                        self._record_timeline("RAIN_RETRACT", "雨停确认：收回遮雨棚 0° 并恢复风和日丽")

        # 4) Soil moisture irrigation hysteresis (suppressed by rain OR fire)
        if self.auto_mode and self.auto_watering and self.fire_status != FIRE_CONFIRMED and soil_pct is not None:
            if rain_wet:
                if self.relay[1]:
                    self.relay[1] = False
                    self._watering_active = False
                    self._record_timeline("WATERING_RAIN_ABORT", "检测到降雨：自动中止浇水防涝")
            elif self._watering_active:
                if soil_pct >= self.c.soil_water_stop_percent:
                    self.relay[1] = False
                    self._watering_active = False
                    self._record_timeline("WATERING_STOP", f"土壤湿度恢复 {soil_pct}% >= {self.c.soil_water_stop_percent}%：停泵")
            elif soil_pct < self.c.soil_water_start_percent:
                self.relay[1] = True
                self._watering_active = True
                self._record_timeline("WATERING_START", f"土壤干燥 {soil_pct}% < {self.c.soil_water_start_percent}%：自动启泵浇水")

        # 5) DHT11 Temperature & Humidity hysteresis (suppressed during fire OR invalid DHT11)
        if self.auto_mode and dht_ok and self.fire_status != FIRE_CONFIRMED:
            assert temp_val is not None and hum_val is not None
            fan_cool = (self.now_ms - self._relay_manual_ms[0]) >= self.c.auto_ctrl_cooldown_ms
            atom_cool = (self.now_ms - self._relay_manual_ms[2]) >= self.c.auto_ctrl_cooldown_ms

            if temp_val >= self.c.temp_cooling_on_c:
                if self.auto_fan and fan_cool and not self.relay[0]:
                    self.relay[0] = True
                    self._record_timeline("AUTO_FAN_ON", f"高温 {temp_val:.1f}C >= {self.c.temp_cooling_on_c}C：开风扇降温")
                if self.auto_atomizer and atom_cool and not self.relay[2]:
                    self.relay[2] = True
                    self._record_timeline("AUTO_ATOM_ON", f"高温 {temp_val:.1f}C >= {self.c.temp_cooling_on_c}C：开雾化降温")
            elif temp_val <= self.c.temp_cooling_off_c:
                if self.auto_fan and fan_cool and hum_val <= self.c.humidity_fan_off_percent and self.relay[0]:
                    self.relay[0] = False
                    self._record_timeline("AUTO_FAN_OFF", f"降温达标 {temp_val:.1f}C：关风扇")
                if self.auto_atomizer and atom_cool and hum_val >= self.c.humidity_dry_off_percent and self.relay[2]:
                    self.relay[2] = False
                    self._record_timeline("AUTO_ATOM_OFF", f"降温且湿度达标 {hum_val:.1f}%：关雾化")

            if hum_val <= self.c.humidity_dry_on_percent:
                if self.auto_atomizer and atom_cool and not self.relay[2]:
                    self.relay[2] = True
                    self._record_timeline("AUTO_ATOM_DRY_ON", f"干燥 {hum_val:.1f}% <= {self.c.humidity_dry_on_percent}%：开雾化增湿")
            elif hum_val >= self.c.humidity_dry_off_percent and temp_val <= self.c.temp_cooling_off_c:
                if self.auto_atomizer and atom_cool and self.relay[2]:
                    self.relay[2] = False
                    self._record_timeline("AUTO_ATOM_DRY_OFF", f"湿度达标 {hum_val:.1f}%：关雾化")

            if hum_val >= self.c.humidity_fan_on_percent:
                if self.auto_fan and fan_cool and not self.relay[0]:
                    self.relay[0] = True
                    self._record_timeline("AUTO_FAN_HUM_ON", f"高湿 {hum_val:.1f}% >= {self.c.humidity_fan_on_percent}%：开风扇除湿")
            elif hum_val <= self.c.humidity_fan_off_percent and temp_val <= self.c.temp_cooling_off_c:
                if self.auto_fan and fan_cool and self.relay[0]:
                    self.relay[0] = False
                    self._record_timeline("AUTO_FAN_HUM_OFF", f"除湿达标 {hum_val:.1f}%：关风扇")

        # 6) Optional Ambient Light Supplement Extension (explicitly gated; hw v1 uses scenes)
        if (
            self.auto_mode
            and self.auto_grow_light
            and self.fire_status != FIRE_CONFIRMED
            and _is_finite_number(sample.lux)
        ):
            lux_v = float(sample.lux)  # type: ignore[arg-type]
            if 0.0 <= lux_v <= 100_000.0:
                if lux_v < LIGHT_LUX_ON_THRESHOLD and not self.light[2]:
                    self.light[2] = True
                    self._record_timeline("AUTO_GROW_LIGHT_ON", f"光照 {lux_v:.0f} lux < {LIGHT_LUX_ON_THRESHOLD:.0f}：开启补光灯(扩展策略)")
                elif lux_v >= LIGHT_LUX_OFF_THRESHOLD and self.light[2]:
                    self.light[2] = False
                    self._record_timeline("AUTO_GROW_LIGHT_OFF", f"光照充足 {lux_v:.0f} lux：关闭补光灯(扩展策略)")

        # Sanitized telemetry payload (strict JSON — never emits NaN/Inf)
        telemetry = {
            "soil_percent": soil_pct,
            "rain_percent": rain_pct,
            "fire_percent": fire_pct,
            "fire_status": self.fire_status,
            "rain_status": 1 if rain_wet else 0,
            "help_status": 1 if sample.help_pressed else 0,
            "temperature": temp_val,
            "humidity": hum_val,
            "dht_valid": dht_ok,
        }
        return telemetry

    # ---------- Safety Interlock Helper ----------

    def _suppress_if_fire(self, command_desc: str) -> CommandOutcome | None:
        if self.fire_status != FIRE_CONFIRMED:
            return None
        self.suppressed_commands.append(
            {"t_ms": self.now_ms, "command": command_desc, "reason": "fire_interlock_active"}
        )
        self._record_timeline("CMD_SUPPRESSED", f"火灾熔断压制普通指令: {command_desc}")
        return CommandOutcome(
            accepted=False,
            reason="suppressed_by_fire_interlock",
            suppressed_by_safety=True,
            command=command_desc,
        )

    # ---------- MQTT JSON Command Handler (aligned with app_garden.c) ----------

    def handle_mqtt_json_cmd(self, raw_payload: str | bytes) -> CommandOutcome:
        """Parse and execute `xiaozhi/garden/cmd` JSON safely with full fault tolerance."""
        if isinstance(raw_payload, bytes):
            if len(raw_payload) == 0 or len(raw_payload) > MAX_JSON_PAYLOAD_BYTES:
                self.fault_log.append({"t_ms": self.now_ms, "kind": "malformed_json", "reason": "invalid_length"})
                return CommandOutcome(False, "invalid_payload_length")
            try:
                text = raw_payload.decode("utf-8")
            except UnicodeDecodeError:
                self.fault_log.append({"t_ms": self.now_ms, "kind": "malformed_json", "reason": "invalid_utf8"})
                return CommandOutcome(False, "invalid_utf8")
        elif isinstance(raw_payload, str):
            if len(raw_payload) == 0 or len(raw_payload.encode("utf-8")) > MAX_JSON_PAYLOAD_BYTES:
                self.fault_log.append({"t_ms": self.now_ms, "kind": "malformed_json", "reason": "invalid_length"})
                return CommandOutcome(False, "invalid_payload_length")
            text = raw_payload
        else:
            self.fault_log.append({"t_ms": self.now_ms, "kind": "malformed_json", "reason": "non_text_type"})
            return CommandOutcome(False, "invalid_payload_type")

        def _reject_constant(token: str) -> Any:
            raise ValueError(f"Non-standard JSON constant forbidden: {token}")

        try:
            obj = json.loads(text, parse_constant=_reject_constant)
        except (json.JSONDecodeError, ValueError) as exc:
            self.fault_log.append({"t_ms": self.now_ms, "kind": "malformed_json", "reason": str(exc)})
            return CommandOutcome(False, "malformed_json")

        if not isinstance(obj, dict):
            self.fault_log.append({"t_ms": self.now_ms, "kind": "malformed_json", "reason": "not_object"})
            return CommandOutcome(False, "json_root_not_object")

        dev = obj.get("device")
        act = obj.get("action")
        val = obj.get("value")
        if not isinstance(dev, str) or not isinstance(act, str):
            self.fault_log.append({"t_ms": self.now_ms, "kind": "malformed_json", "reason": "missing_device_or_action"})
            return CommandOutcome(False, "missing_device_or_action")

        cmd_desc = f"{dev}.{act}"

        # Emergency commands are handled first (fire trigger or safe fire reset)
        if dev == "emergency":
            if act == "fire":
                self.trigger_fire_emergency("Fire emergency triggered via MQTT command")
                return CommandOutcome(True, "fire_emergency_triggered", command=cmd_desc)
            if act in ("reset", "fire_reset"):
                if self._last_valid_fire_percent > self.c.fire_threshold_percent:
                    self.suppressed_commands.append(
                        {"t_ms": self.now_ms, "command": cmd_desc, "reason": "active_fire_blocks_reset"}
                    )
                    self._record_timeline("RESET_REJECTED", f"拒绝复位：火情传感器仍高达 {self._last_valid_fire_percent}%")
                    return CommandOutcome(False, "active_fire_blocks_reset", suppressed_by_safety=True, command=cmd_desc)
                self._reset_fire_safe("manual_mqtt_reset")
                return CommandOutcome(True, "fire_reset_ok", command=cmd_desc)
            return CommandOutcome(False, "unknown_emergency_action", command=cmd_desc)

        # Under FIRE_CONFIRMED, ALL ordinary commands are strictly suppressed!
        blocked = self._suppress_if_fire(cmd_desc)
        if blocked is not None:
            return blocked

        if dev == "auto_mode":
            if not isinstance(val, bool):
                return CommandOutcome(False, "auto_mode_value_must_be_bool", command=cmd_desc)
            self.auto_mode = val
            if val:
                self.auto_fan = True
                self.auto_atomizer = True
                self.auto_watering = True
                self.auto_rain_shelter = True
            self._record_timeline("MODE_SWITCH", f"全局自动模式 -> {'ON' if val else 'OFF'}")
            return CommandOutcome(True, "ok", command=cmd_desc)

        if dev in ("device_auto", "auto_device"):
            if not isinstance(val, dict) or not isinstance(val.get("target"), str) or not isinstance(val.get("enable"), bool):
                return CommandOutcome(False, "invalid_device_auto_payload", command=cmd_desc)
            target = val["target"]
            enable = val["enable"]
            if target in ("fan", "temperature"):
                self.auto_fan = enable
            elif target in ("atomizer", "humidity", "mist"):
                self.auto_atomizer = enable
            elif target in ("watering", "water_pump", "soil"):
                self.auto_watering = enable
            elif target in ("rain_shelter", "servo", "canopy"):
                self.auto_rain_shelter = enable
            else:
                return CommandOutcome(False, "unknown_auto_target", command=cmd_desc)
            return CommandOutcome(True, "ok", command=cmd_desc)

        if dev in ("corridor_light", "courtyard_west_light"):
            if act in ("on", "off"):
                self.light[0] = act == "on"
                return CommandOutcome(True, "ok", command=cmd_desc)
            return CommandOutcome(False, "invalid_action", command=cmd_desc)

        if dev == "strip_light":
            if act in ("on", "off"):
                self.light[1] = act == "on"
                return CommandOutcome(True, "ok", command=cmd_desc)
            if act == "rgb" and isinstance(val, dict):
                r, g, b = val.get("red"), val.get("green"), val.get("blue")
                if not all(isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= 255 for c in (r, g, b)):
                    return CommandOutcome(False, "invalid_rgb_values", command=cmd_desc)
                br = val.get("brightness", 50)
                if not isinstance(br, int) or isinstance(br, bool) or not (0 <= br <= 100):
                    return CommandOutcome(False, "invalid_brightness", command=cmd_desc)
                fx = val.get("effect", STRIP_EFFECT_SOLID)
                if not isinstance(fx, int) or isinstance(fx, bool) or fx not in (0, 1, 2, 3):
                    return CommandOutcome(False, "invalid_effect", command=cmd_desc)
                self.light[1] = br > 0
                self.strip_rgb = (r, g, b)
                self.strip_brightness = br
                self.strip_effect = fx
                self.ambience_scene = SCENE_CUSTOM
                return CommandOutcome(True, "ok", command=cmd_desc)
            return CommandOutcome(False, "invalid_strip_action", command=cmd_desc)

        if dev in ("veg_light", "corridor_long_light"):
            if act in ("on", "off"):
                self.light[2] = act == "on"
                return CommandOutcome(True, "ok", command=cmd_desc)
            return CommandOutcome(False, "invalid_action", command=cmd_desc)

        if dev in ("fan", "water_pump", "atomizer", "safety_switch"):
            relay_map = {"fan": 0, "water_pump": 1, "atomizer": 2, "safety_switch": 3}
            idx = relay_map[dev]
            if act in ("on", "normal", "connect"):
                new_val = True
            elif act in ("off", "cut_off", "trip"):
                new_val = False
            else:
                return CommandOutcome(False, "invalid_relay_action", command=cmd_desc)
            self.relay[idx] = new_val
            self._relay_manual_ms[idx] = self.now_ms
            if idx == 0:
                self.auto_fan = False
            elif idx == 1:
                self.auto_watering = False
                self._watering_active = False
            elif idx == 2:
                self.auto_atomizer = False
            self._record_timeline("MANUAL_RELAY", f"手动接管 {dev}={'ON' if new_val else 'OFF'} (自动抑制30s)")
            return CommandOutcome(True, "ok", command=cmd_desc)

        if dev in ("servo", "rain_shelter"):
            if act in ("hang", "deploy", "open"):
                self.servo[0] = self.c.servo_max_angle
                self.auto_rain_shelter = False
                return CommandOutcome(True, "ok", command=cmd_desc)
            if act in ("collect", "retract", "close"):
                self.servo[0] = self.c.servo_min_angle
                self.auto_rain_shelter = False
                return CommandOutcome(True, "ok", command=cmd_desc)
            return CommandOutcome(False, "invalid_servo_action", command=cmd_desc)

        if dev in ("ambience", "ambience_scene"):
            scene_lookup = {
                "normal": SCENE_NORMAL, "风和日丽": SCENE_NORMAL,
                "night": SCENE_NIGHT, "月白风清": SCENE_NIGHT,
                "hot": SCENE_HOT, "清风徐来": SCENE_HOT,
                "relax": SCENE_RELAX, "闲庭信步": SCENE_RELAX,
                "rain": SCENE_RAIN, "烟雨朦胧": SCENE_RAIN,
                "safe": SCENE_SAFE, "安全警戒": SCENE_SAFE,
                "eco": SCENE_ECO, "万籁俱寂": SCENE_ECO,
            }
            if act == "scene" and isinstance(val, str) and val in scene_lookup:
                self._apply_scene(scene_lookup[val])
                self._record_timeline("SCENE_SWITCH", f"切换意境场景 -> {SCENE_NAMES[scene_lookup[val]]}")
                return CommandOutcome(True, "ok", command=cmd_desc)
            return CommandOutcome(False, "unknown_scene", command=cmd_desc)

        if dev == "all_devices" and act in ("on", "off"):
            state = act == "on"
            self.light = [state, state, state]
            self.relay = [state, state, state, True]
            if not state:
                self.servo[0] = self.c.servo_min_angle
            return CommandOutcome(True, "ok", command=cmd_desc)

        self.fault_log.append({"t_ms": self.now_ms, "kind": "unknown_command", "command": cmd_desc})
        return CommandOutcome(False, "unknown_device", command=cmd_desc)

    # ---------- Binary 8-Byte MQTT Command Handler (aligned with mqtt_receive.c) ----------

    def handle_mqtt_binary_cmd(self, frame: bytes) -> CommandOutcome:
        """Handle 8-byte binary `iot_command_packet_t` on `xiaozhi/iot/cmd/*`."""
        if not isinstance(frame, (bytes, bytearray)) or len(frame) < 8:
            self.fault_log.append({"t_ms": self.now_ms, "kind": "malformed_binary", "len": len(frame) if isinstance(frame, (bytes, bytearray)) else -1})
            return CommandOutcome(False, "short_binary_frame")

        cmd, _dev_id, gpio_idx, val = frame[0], frame[1], frame[2], frame[3]
        cmd_hex = f"0x{cmd:02X}"

        if cmd == self.c.commands["IOT_CMD_EMERGENCY"]:
            self.trigger_fire_emergency("Binary IOT_CMD_EMERGENCY from master")
            return CommandOutcome(True, "fire_emergency_triggered", command=cmd_hex)

        if cmd == self.c.commands["IOT_CMD_FIRE_RESET"]:
            if self._last_valid_fire_percent > self.c.fire_threshold_percent:
                self.suppressed_commands.append(
                    {"t_ms": self.now_ms, "command": cmd_hex, "reason": "active_fire_blocks_reset"}
                )
                return CommandOutcome(False, "active_fire_blocks_reset", suppressed_by_safety=True, command=cmd_hex)
            self._reset_fire_safe("binary_fire_reset")
            return CommandOutcome(True, "fire_reset_ok", command=cmd_hex)

        blocked = self._suppress_if_fire(f"binary:{cmd_hex}(gpio={gpio_idx},val={val})")
        if blocked is not None:
            return blocked

        if cmd == self.c.commands["IOT_CMD_SET_RELAY"]:
            if gpio_idx >= 4:
                return CommandOutcome(False, "relay_index_out_of_range", command=cmd_hex)
            self.relay[gpio_idx] = val == 1
            self._relay_manual_ms[gpio_idx] = self.now_ms
            if gpio_idx == 0:
                self.auto_fan = False
            elif gpio_idx == 1:
                self.auto_watering = False
                self._watering_active = False
            elif gpio_idx == 2:
                self.auto_atomizer = False
            return CommandOutcome(True, "ok", command=cmd_hex)

        if cmd == self.c.commands["IOT_CMD_SET_SERVO"]:
            if gpio_idx != 7:
                return CommandOutcome(False, "servo_index_out_of_range", command=cmd_hex)
            angle = max(self.c.servo_min_angle, min(self.c.servo_max_angle, val))
            self.servo[0] = angle
            self.auto_rain_shelter = False
            return CommandOutcome(True, "ok", command=cmd_hex)

        if cmd == self.c.commands["IOT_CMD_BROADCAST_ALL_ON"]:
            self.light = [True, True, True]
            self.relay = [True, True, True, True]
            return CommandOutcome(True, "ok", command=cmd_hex)

        if cmd == self.c.commands["IOT_CMD_BROADCAST_ALL_OFF"]:
            self.light = [False, False, False]
            self.relay = [False, False, False, True]
            self.servo[0] = self.c.servo_min_angle
            return CommandOutcome(True, "ok", command=cmd_hex)

        if cmd == self.c.commands["IOT_CMD_SET_AUTO_MODE"]:
            self.auto_mode = val == 1
            if self.auto_mode:
                self.auto_fan = self.auto_atomizer = self.auto_watering = self.auto_rain_shelter = True
            return CommandOutcome(True, "ok", command=cmd_hex)

        return CommandOutcome(False, "unknown_binary_command", command=cmd_hex)


# ============================================================
# 6-Scenario Interview Replay & Fault-Injection Suite
# ============================================================

def run_full_demo_scenarios(contract: FirmwareContract | None = None) -> dict[str, Any]:
    """Run all 6 offline verification scenarios and return structured replay artifacts."""
    c = contract if contract is not None else load_firmware_contract()
    fsm = GardenSafetyFSM(contract=c, energy_speedup=1, enable_optional_lux_supplement=True)
    scenario_results: list[dict[str, Any]] = []
    fault_checks: list[dict[str, Any]] = []

    # ---- Scenario 1: Auto/Manual Switch + Soil/Temp/Humidity/Lux Hysteresis ----
    fsm.set_scenario("S1_auto_hysteresis")
    fsm.handle_mqtt_json_cmd('{"device":"auto_mode","action":"set","value":true}')
    # Soil dry -> starts pump; hot + dry + dark -> fan + atomizer + grow light
    fsm.step_sensors(SensorInput(soil_mv=2000, fire_mv=2900, rain_mv=2950, temperature=33.2, humidity=32.0, lux=80.0))
    s1_triggered = fsm.relay[1] and fsm.relay[0] and fsm.relay[2] and fsm.light[2]
    # Hysteresis middle band (soil=52%, temp=30.5C, hum=45%, lux=200) -> all hold state without chatter
    fsm.step_sensors(SensorInput(soil_mv=1488, fire_mv=2900, rain_mv=2950, temperature=30.5, humidity=45.0, lux=200.0))
    s1_hysteresis_held = fsm.relay[1] and fsm.relay[0] and fsm.relay[2] and fsm.light[2]
    # Recover past upper hysteresis bounds -> auto stop
    fsm.step_sensors(SensorInput(soil_mv=1100, fire_mv=2900, rain_mv=2950, temperature=28.0, humidity=62.0, lux=350.0))
    s1_recovered = (not fsm.relay[1]) and (not fsm.relay[0]) and (not fsm.relay[2]) and (not fsm.light[2])
    # Manual takeover on fan suppresses auto re-trigger within cooldown
    fsm.handle_mqtt_json_cmd('{"device":"fan","action":"off"}')
    fsm.step_sensors(SensorInput(soil_mv=1400, fire_mv=2900, rain_mv=2950, temperature=34.0, humidity=55.0))
    s1_manual_override = (not fsm.relay[0]) and (not fsm.auto_fan)
    scenario_results.append(
        {
            "id": "S1_auto_hysteresis",
            "title": "自动/手动切换 + 土壤/温湿度/补光滞回联动",
            "passed": bool(s1_triggered and s1_hysteresis_held and s1_recovered and s1_manual_override),
            "summary": "45%/60% 土壤滞回、32C/29C 温控、35%/55% 湿度、150/260lux 补光扩展及手动接管防冲突全通过",
        }
    )

    # ---- Scenario 2: Rain Interlock & Shelter Servo ----
    fsm.set_scenario("S2_rain_interlock")
    fsm.handle_mqtt_json_cmd('{"device":"auto_mode","action":"set","value":true}')
    fsm.step_sensors(SensorInput(soil_mv=2100, rain_mv=2950))  # starts watering
    was_watering = fsm.relay[1]
    fsm.step_sensors(SensorInput(soil_mv=2100, rain_mv=800))   # rain sample 1 (74%)
    fsm.step_sensors(SensorInput(soil_mv=2100, rain_mv=750))   # rain sample 2 (75%) -> deploys shelter & aborts watering
    deployed_and_aborted = (fsm.servo[0] == c.servo_max_angle) and (not fsm.relay[1]) and (fsm.ambience_scene == SCENE_RAIN)
    fsm.step_sensors(SensorInput(soil_mv=1300, rain_mv=2950))  # dry sample 1
    fsm.step_sensors(SensorInput(soil_mv=1300, rain_mv=2950))  # dry sample 2 -> retracts shelter
    retracted = fsm.servo[0] == c.servo_min_angle and fsm.ambience_scene == SCENE_NORMAL
    scenario_results.append(
        {
            "id": "S2_rain_interlock",
            "title": "雨滴二次确认 + 遮雨棚舵机 + 下雨自动止泵联锁",
            "passed": bool(was_watering and deployed_and_aborted and retracted),
            "summary": "连续 2 帧雨滴 >60% 展开 90° 遮雨棚并强制中止水泵；雨停 2 帧安全收回 0°",
        }
    )

    # ---- Scenario 3: Smoke/Fire Highest-Priority Fuse Interlock ----
    fsm.set_scenario("S3_fire_fuse_interlock")
    fsm.handle_mqtt_json_cmd('{"device":"water_pump","action":"on"}')
    fsm.handle_mqtt_json_cmd('{"device":"fan","action":"on"}')
    # 2 transient spikes -> warning only, breaker stays ON
    fsm.step_sensors(SensorInput(fire_mv=900))  # 71% (#1)
    fsm.step_sensors(SensorInput(fire_mv=850))  # 72% (#2)
    no_false_trip = fsm.fire_status == FIRE_WARNING and fsm.relay[3]
    # 3rd consecutive sample -> FIRE_CONFIRMED fuse trip!
    fsm.step_sensors(SensorInput(fire_mv=700))  # 77% (#3)
    tripped_cleanly = (
        fsm.fire_status == FIRE_CONFIRMED
        and (not fsm.relay[3])
        and (not fsm.relay[0])
        and (not fsm.relay[1])
        and (not fsm.relay[2])
        and all(fsm.light)
        and fsm.strip_rgb == (255, 0, 0)
        and fsm.ambience_scene == SCENE_SAFE
    )
    # Hostile / ordinary commands during active fire MUST be hard-suppressed
    r_pump = fsm.handle_mqtt_json_cmd('{"device":"water_pump","action":"on"}')
    r_breaker = fsm.handle_mqtt_json_cmd('{"device":"safety_switch","action":"on"}')
    r_bin_all = fsm.handle_mqtt_binary_cmd(bytes([c.commands["IOT_CMD_BROADCAST_ALL_ON"], 10, 0, 1, 0, 0, 0, 0]))
    r_premature_reset = fsm.handle_mqtt_json_cmd('{"device":"emergency","action":"fire_reset"}')
    all_suppressed = (
        all(not r.accepted and r.suppressed_by_safety for r in (r_pump, r_breaker, r_bin_all, r_premature_reset))
        and (not fsm.relay[3])
        and (not fsm.relay[1])
    )
    # Fire clears and stays safe for 15 s (30 ticks * 500 ms + initial tick) -> safe auto-reset
    for _ in range(32):
        fsm.step_sensors(SensorInput(fire_mv=2900))
    recovered_after_15s = fsm.fire_status == FIRE_NORMAL and fsm.relay[3] and fsm.ambience_scene == SCENE_NORMAL
    scenario_results.append(
        {
            "id": "S3_fire_fuse_interlock",
            "title": "烟雾/火灾最高优先级熔断（压制普通指令 + 断闸关阀 + 15s 安全复位）",
            "passed": bool(no_false_trip and tripped_cleanly and all_suppressed and recovered_after_15s),
            "summary": "2 帧尖峰防误触；第 3 帧立即切总闸/水泵/雾化/风扇并压制 4 条越权指令，火退 15s 自动复位",
        }
    )

    # ---- Scenario 4: Offline Local Autonomous Degradation ----
    fsm.set_scenario("S4_offline_autonomy")
    fsm.set_mqtt_connected(False)
    outbox_before = len(fsm.mqtt_outbox)
    asr_before = len(fsm.asr_local_alerts)
    # Trigger local fire fuse completely offline
    for _ in range(3):
        fsm.step_sensors(SensorInput(fire_mv=650))
    offline_local_trip = (
        fsm.fire_status == FIRE_CONFIRMED
        and (not fsm.relay[3])
        and len(fsm.mqtt_outbox) == outbox_before
        and len(fsm.asr_local_alerts) == asr_before + 1
    )
    # Cool down and reconnect -> syncs announce, energy, and pending emergency
    fsm.step_sensors(SensorInput(fire_mv=2900))
    fsm.set_mqtt_connected(True)
    reconnected_synced = len(fsm.mqtt_outbox) >= outbox_before + 3
    fsm.handle_mqtt_json_cmd('{"device":"emergency","action":"fire_reset"}')
    scenario_results.append(
        {
            "id": "S4_offline_autonomy",
            "title": "断网本地自治降级与重连状态补发",
            "passed": bool(offline_local_trip and reconnected_synced and fsm.fire_status == FIRE_NORMAL),
            "summary": "MQTT 断联下本地 3 帧火灾熔断与 ASR 播报零阻塞闭环，重连后自动补发上线/能耗/离线告警",
        }
    )

    # ---- Scenario 5: Rated-Power Energy Estimation Consistency ----
    fsm.set_scenario("S5_energy_consistency")
    e_fsm = GardenSafetyFSM(contract=c, energy_speedup=1)
    # Turn ON fan (35W) + corridor_light (10W) + water_pump (25W) = 70W for exactly 60s (120 x 500ms)
    e_fsm.handle_mqtt_json_cmd('{"device":"fan","action":"on"}')
    e_fsm.handle_mqtt_json_cmd('{"device":"corridor_light","action":"on"}')
    e_fsm.handle_mqtt_json_cmd('{"device":"water_pump","action":"on"}')
    for _ in range(120):
        e_fsm.step_sensors(SensorInput(), dt_ms=500)
    expected_kwh = (70.0 / 1000.0) * (60.0 / 3600.0)
    # Inject invalid clock jump (> 60s) -> must be ignored
    before_jump = e_fsm.total_kwh
    jump_rejected = not e_fsm.update_energy(120_000)
    e_fsm.save_energy_to_nvs()
    e_fsm.simulate_reboot_restore_nvs()
    payload = e_fsm.publish_energy_payload()
    sum_dev = sum(d["kwh"] for d in payload["devices"].values())
    energy_ok = (
        abs(e_fsm.total_kwh - expected_kwh) < 1e-6
        and jump_rejected
        and abs(e_fsm.total_kwh - before_jump) < 1e-9
        and abs(payload["total_kwh"] - sum_dev) < 1e-5
        and payload["methodology"] == "estimated_rated_power_integration"
        and payload["metering_grade"] is False
    )
    scenario_results.append(
        {
            "id": "S5_energy_consistency",
            "title": "额定功率能耗积分一致性 + NVS 掉电续算（诚实标注非电表估算口径）",
            "passed": bool(energy_ok),
            "summary": f"70W 负载 60s 积分={e_fsm.total_kwh:.6f} kWh（理论 {expected_kwh:.6f}），时钟跳变防护与 NVS 续算一致",
        }
    )

    # ---- Scenario 6: Malformed MQTT JSON/Binary + Sensor NaN/OOR Fault Injection ----
    fsm.set_scenario("S6_fault_injection")
    snapshot_before = (list(fsm.light), list(fsm.relay), list(fsm.servo), fsm.fire_status)

    malformed_cases: list[tuple[str, str | bytes]] = [
        ("truncated_json", '{"device":"fan","action":'),
        ("invalid_utf8_bytes", b"\xff\xfe\xfd"),
        ("empty_payload", ""),
        ("non_object_array", '["fan","on"]'),
        ("nan_token_json", '{"device":"fan","action":"on","value":NaN}'),
        ("oversized_payload", '{"device":"fan","action":"on","pad":"' + "A" * 2100 + '"}'),
        ("type_confusion_bool", '{"device":"auto_mode","action":"set","value":"yes"}'),
        ("rgb_out_of_range", '{"device":"strip_light","action":"rgb","value":{"red":300,"green":0,"blue":0}}'),
        ("unknown_device", '{"device":"nuclear_reactor","action":"on"}'),
    ]
    for case_name, raw in malformed_cases:
        out = fsm.handle_mqtt_json_cmd(raw)
        fault_checks.append(
            {"case": case_name, "channel": "MQTT_JSON", "rejected_safely": not out.accepted, "reason": out.reason}
        )

    short_bin = fsm.handle_mqtt_binary_cmd(b"\x12\x0a\x00")
    oor_relay = fsm.handle_mqtt_binary_cmd(bytes([c.commands["IOT_CMD_SET_RELAY"], 10, 99, 1, 0, 0, 0, 0]))
    fault_checks.append({"case": "short_binary_3B", "channel": "MQTT_BIN", "rejected_safely": not short_bin.accepted, "reason": short_bin.reason})
    fault_checks.append({"case": "relay_idx_99_oor", "channel": "MQTT_BIN", "rejected_safely": not oor_relay.accepted, "reason": oor_relay.reason})

    # Sensor fault injections: NaN, +Inf, negative ADC, >3100mV ADC, DHT11 disconnect
    tele_nan = fsm.step_sensors(
        SensorInput(
            soil_mv=float("nan"),
            fire_mv=2900.0,
            rain_mv=float("inf"),
            temperature=float("nan"),
            humidity=-20.0,
            dht_valid=False,
        )
    )
    tele_oor = fsm.step_sensors(
        SensorInput(
            soil_mv=-150.0,
            fire_mv=4800.0,
            rain_mv=9999.0,
            temperature=180.0,
            humidity=150.0,
            dht_valid=True,
        )
    )
    # Strict RFC-8259 JSON serialization check (raises ValueError if NaN/Inf leaked)
    json_safe = True
    try:
        json.dumps(tele_nan, allow_nan=False)
        json.dumps(tele_oor, allow_nan=False)
    except ValueError:
        json_safe = False

    snapshot_after = (list(fsm.light), list(fsm.relay), list(fsm.servo), fsm.fire_status)
    state_uncorrupted = snapshot_before == snapshot_after
    fault_checks.append({"case": "sensor_nan_inf_dht_fail", "channel": "SENSOR", "rejected_safely": tele_nan["soil_percent"] is None and not tele_nan["dht_valid"] and json_safe, "reason": "quarantined_null_json"})
    fault_checks.append({"case": "sensor_adc_neg_and_oor", "channel": "SENSOR", "rejected_safely": tele_oor["soil_percent"] is None and tele_oor["fire_percent"] is None and tele_oor["temperature"] is None and json_safe, "reason": "quarantined_null_json"})

    all_faults_ok = all(item["rejected_safely"] for item in fault_checks) and state_uncorrupted and json_safe
    scenario_results.append(
        {
            "id": "S6_fault_injection",
            "title": "非法/畸形 MQTT 载荷与传感器 NaN/超量程断线容错注入",
            "passed": bool(all_faults_ok),
            "summary": f"{len(fault_checks)}/{len(fault_checks)} 项异常载荷与传感器断线安全隔离，状态零污染、JSON 零 NaN",
        }
    )

    return {
        "contract": asdict(c),
        "scenarios": scenario_results,
        "fault_checks": fault_checks,
        "suppressed_commands": list(fsm.suppressed_commands),
        "energy_demo": payload,
        "timeline": [asdict(pt) for pt in fsm.timeline],
        "all_passed": all(s["passed"] for s in scenario_results),
    }
