"""Offline regression & fault-injection test suite for the Smart Garden Safety FSM."""

from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import garden_safety_sim as sim  # noqa: E402
import render_timeline_report  # noqa: E402
import run_demo  # noqa: E402


class FirmwareContractSyncTests(unittest.TestCase):
    """Verify offline model stays synchronized with real ESP32-S3 C headers."""

    @classmethod
    def setUpClass(cls):
        cls.contract = sim.load_firmware_contract()

    def test_sensor_thresholds_match_sensor_config_h(self):
        c = self.contract
        self.assertEqual(c.adc_sample_interval_ms, 500)
        self.assertEqual(c.fire_threshold_percent, 60)
        self.assertEqual(c.fire_threshold_samples, 3)
        self.assertEqual(c.fire_clear_time_ms, 15000)
        self.assertEqual(c.rain_threshold_percent, 60)
        self.assertEqual(c.rain_trigger_count, 2)
        self.assertEqual(c.soil_water_start_percent, 45)
        self.assertEqual(c.soil_water_stop_percent, 60)
        self.assertAlmostEqual(c.temp_cooling_on_c, 32.0)
        self.assertAlmostEqual(c.temp_cooling_off_c, 29.0)
        self.assertAlmostEqual(c.humidity_dry_on_percent, 35.0)
        self.assertAlmostEqual(c.humidity_dry_off_percent, 55.0)
        self.assertAlmostEqual(c.humidity_fan_on_percent, 80.0)
        self.assertAlmostEqual(c.humidity_fan_off_percent, 70.0)

    def test_protocol_topics_commands_and_rated_watts_match_header(self):
        c = self.contract
        self.assertEqual(c.topics["cmd_broadcast"], "xiaozhi/iot/cmd/broadcast")
        self.assertEqual(c.topics["emergency_prefix"], "xiaozhi/iot/emergency/")
        self.assertEqual(c.topics["energy_prefix"], "xiaozhi/iot/energy/")
        self.assertEqual(c.commands["IOT_CMD_EMERGENCY"], 0x34)
        self.assertEqual(c.commands["IOT_CMD_SET_AUTO_MODE"], 0x35)
        self.assertEqual(c.commands["IOT_CMD_FIRE_RESET"], 0x36)
        self.assertEqual(
            c.rated_watts,
            {
                "corridor_light": 10,
                "strip_light": 15,
                "veg_light": 12,
                "fan": 35,
                "water_pump": 25,
                "atomizer": 15,
            },
        )


class ModeAndAutomationLinkageTests(unittest.TestCase):
    def setUp(self):
        self.fsm = sim.GardenSafetyFSM(enable_optional_lux_supplement=True)

    def test_auto_manual_switch_and_manual_takeover_disarms_device_auto(self):
        out = self.fsm.handle_mqtt_json_cmd('{"device":"auto_mode","action":"set","value":true}')
        self.assertTrue(out.accepted)
        self.assertTrue(self.fsm.auto_mode)
        self.assertTrue(self.fsm.auto_fan and self.fsm.auto_watering and self.fsm.auto_atomizer and self.fsm.auto_rain_shelter)

        # Manual fan OFF disables auto_fan so high temperature will not fight user
        out_m = self.fsm.handle_mqtt_json_cmd('{"device":"fan","action":"off"}')
        self.assertTrue(out_m.accepted)
        self.assertFalse(self.fsm.auto_fan)
        self.fsm.step_sensors(sim.SensorInput(temperature=35.0, humidity=55.0))
        self.assertFalse(self.fsm.relay[0])
        self.assertTrue(self.fsm.relay[2])  # atomizer remains auto-active

        # Re-enabling single device auto respects 30s cooldown then re-engages
        self.fsm.handle_mqtt_json_cmd('{"device":"device_auto","action":"set","value":{"target":"fan","enable":true}}')
        self.fsm.step_sensors(sim.SensorInput(temperature=35.0, humidity=55.0), dt_ms=5000)
        self.assertFalse(self.fsm.relay[0])  # still inside 30s manual cooldown
        self.fsm.step_sensors(sim.SensorInput(temperature=35.0, humidity=55.0), dt_ms=30000)
        self.assertTrue(self.fsm.relay[0])

    def test_soil_temp_humidity_and_optional_lux_hysteresis(self):
        self.fsm.handle_mqtt_json_cmd('{"device":"auto_mode","action":"set","value":true}')

        # Dry soil (35% < 45%), hot (33C >= 32C), dry air (30% <= 35%), low lux (90 < 150)
        self.fsm.step_sensors(sim.SensorInput(soil_mv=2015, temperature=33.0, humidity=30.0, lux=90.0))
        self.assertTrue(self.fsm.relay[1])   # water_pump ON
        self.assertTrue(self.fsm.relay[0])   # fan ON
        self.assertTrue(self.fsm.relay[2])   # atomizer ON
        self.assertTrue(self.fsm.light[2])   # veg/grow light ON (optional extension)

        # Deadband middle values must hold ON without chatter
        self.fsm.step_sensors(sim.SensorInput(soil_mv=1450, temperature=30.5, humidity=45.0, lux=200.0))
        self.assertTrue(self.fsm.relay[1] and self.fsm.relay[0] and self.fsm.relay[2] and self.fsm.light[2])

        # Safe thresholds turn all OFF
        self.fsm.step_sensors(sim.SensorInput(soil_mv=1050, temperature=28.0, humidity=60.0, lux=320.0))
        self.assertFalse(self.fsm.relay[1])
        self.assertFalse(self.fsm.relay[0])
        self.assertFalse(self.fsm.relay[2])
        self.assertFalse(self.fsm.light[2])

    def test_rain_requires_two_samples_deploys_shelter_and_cancels_watering(self):
        self.fsm.handle_mqtt_json_cmd('{"device":"auto_mode","action":"set","value":true}')
        self.fsm.step_sensors(sim.SensorInput(soil_mv=2200, rain_mv=2900))
        self.assertTrue(self.fsm.relay[1])  # watering active

        # Sample 1 of rain (>60%): watering cancels immediately on rain_wet, shelter waits for 2nd confirmation
        self.fsm.step_sensors(sim.SensorInput(soil_mv=2200, rain_mv=700))
        self.assertFalse(self.fsm.relay[1])
        self.assertEqual(self.fsm.servo[0], 0)

        # Sample 2 of rain: shelter deploys to 90 deg and switches scene to RAIN
        self.fsm.step_sensors(sim.SensorInput(soil_mv=2200, rain_mv=700))
        self.assertEqual(self.fsm.servo[0], 90)
        self.assertEqual(self.fsm.ambience_scene, sim.SCENE_RAIN)

        # 2 dry samples retract shelter back to 0 deg
        self.fsm.step_sensors(sim.SensorInput(soil_mv=1200, rain_mv=2900))
        self.fsm.step_sensors(sim.SensorInput(soil_mv=1200, rain_mv=2900))
        self.assertEqual(self.fsm.servo[0], 0)
        self.assertEqual(self.fsm.ambience_scene, sim.SCENE_NORMAL)

    def test_high_humidity_triggers_fan_dehumidification_with_hysteresis(self):
        self.fsm.handle_mqtt_json_cmd('{"device":"auto_mode","action":"set","value":true}')
        # Humidity 84% >= 80% turns fan ON even at mild 25C
        self.fsm.step_sensors(sim.SensorInput(temperature=25.0, humidity=84.0))
        self.assertTrue(self.fsm.relay[0])
        # Middle band 75% holds fan ON
        self.fsm.step_sensors(sim.SensorInput(temperature=25.0, humidity=75.0))
        self.assertTrue(self.fsm.relay[0])
        # Drops to 68% <= 70% turns fan OFF
        self.fsm.step_sensors(sim.SensorInput(temperature=25.0, humidity=68.0))
        self.assertFalse(self.fsm.relay[0])

    def test_ambience_scenes_and_binary_servo_angle_clamping(self):
        res_night = self.fsm.handle_mqtt_json_cmd('{"device":"ambience","action":"scene","value":"月白风清"}')
        self.assertTrue(res_night.accepted)
        self.assertEqual(self.fsm.ambience_scene, sim.SCENE_NIGHT)
        self.assertEqual(self.fsm.strip_brightness, 15)

        res_eco = self.fsm.handle_mqtt_json_cmd('{"device":"ambience","action":"scene","value":"万籁俱寂"}')
        self.assertTrue(res_eco.accepted)
        self.assertEqual(self.fsm.light, [False, False, False])
        self.assertEqual(self.fsm.strip_brightness, 0)

        # Binary servo angle > 90 deg must clamp to SERVO_MAX_ANGLE (90)
        c = self.fsm.c
        res_servo = self.fsm.handle_mqtt_binary_cmd(bytes([c.commands["IOT_CMD_SET_SERVO"], 10, 7, 180, 0, 0, 0, 0]))
        self.assertTrue(res_servo.accepted)
        self.assertEqual(self.fsm.servo[0], 90)
        self.assertFalse(self.fsm.auto_rain_shelter)


class FireHighestPriorityInterlockTests(unittest.TestCase):
    def setUp(self):
        self.fsm = sim.GardenSafetyFSM()

    def test_transient_fire_spikes_do_not_false_trip(self):
        self.fsm.step_sensors(sim.SensorInput(fire_mv=800))  # 74% (#1)
        self.fsm.step_sensors(sim.SensorInput(fire_mv=800))  # 74% (#2)
        self.assertEqual(self.fsm.fire_status, sim.FIRE_WARNING)
        self.assertTrue(self.fsm.relay[3])  # safety switch still ON

        self.fsm.step_sensors(sim.SensorInput(fire_mv=2900))  # cleared -> resets counter
        self.assertEqual(self.fsm.fire_status, sim.FIRE_NORMAL)
        self.assertTrue(self.fsm.relay[3])

    def test_three_consecutive_fire_samples_trip_breaker_and_suppress_ordinary_commands(self):
        self.fsm.handle_mqtt_json_cmd('{"device":"fan","action":"on"}')
        self.fsm.handle_mqtt_json_cmd('{"device":"water_pump","action":"on"}')
        self.fsm.handle_mqtt_json_cmd('{"device":"atomizer","action":"on"}')

        for _ in range(3):
            self.fsm.step_sensors(sim.SensorInput(fire_mv=600))  # 81%

        self.assertEqual(self.fsm.fire_status, sim.FIRE_CONFIRMED)
        self.assertFalse(self.fsm.relay[3])  # safety switch CUT OFF
        self.assertFalse(self.fsm.relay[0])  # fan OFF
        self.assertFalse(self.fsm.relay[1])  # pump OFF
        self.assertFalse(self.fsm.relay[2])  # atomizer OFF
        self.assertEqual(self.fsm.light, [True, True, True])
        self.assertEqual(self.fsm.strip_rgb, (255, 0, 0))
        self.assertEqual(self.fsm.strip_effect, sim.STRIP_EFFECT_ALERT)
        self.assertEqual(self.fsm.ambience_scene, sim.SCENE_SAFE)
        self.assertEqual(len(self.fsm.asr_local_alerts), 1)
        self.assertEqual(self.fsm.asr_local_alerts[0]["type"], "fire")

        # Attempt ordinary JSON & binary commands while fire is active -> ALL MUST BE SUPPRESSED
        blocked_json = [
            '{"device":"safety_switch","action":"on"}',
            '{"device":"water_pump","action":"on"}',
            '{"device":"fan","action":"on"}',
            '{"device":"all_devices","action":"on"}',
            '{"device":"ambience","action":"scene","value":"eco"}',
            '{"device":"emergency","action":"fire_reset"}',  # fire still > 60%!
        ]
        for raw in blocked_json:
            res = self.fsm.handle_mqtt_json_cmd(raw)
            self.assertFalse(res.accepted, f"command should be blocked during fire: {raw}")
            self.assertTrue(res.suppressed_by_safety)

        c = self.fsm.c
        bin_all_on = bytes([c.commands["IOT_CMD_BROADCAST_ALL_ON"], 10, 0, 1, 0, 0, 0, 0])
        res_bin = self.fsm.handle_mqtt_binary_cmd(bin_all_on)
        self.assertFalse(res_bin.accepted)
        self.assertTrue(res_bin.suppressed_by_safety)

        # Verify hardware outputs remained strictly cut off
        self.assertFalse(self.fsm.relay[3])
        self.assertFalse(self.fsm.relay[0])
        self.assertFalse(self.fsm.relay[1])
        self.assertFalse(self.fsm.relay[2])

        # Once fire drops <= 60%, manual reset succeeds
        self.fsm.step_sensors(sim.SensorInput(fire_mv=2800))
        ok_reset = self.fsm.handle_mqtt_json_cmd('{"device":"emergency","action":"fire_reset"}')
        self.assertTrue(ok_reset.accepted)
        self.assertEqual(self.fsm.fire_status, sim.FIRE_NORMAL)
        self.assertTrue(self.fsm.relay[3])

    def test_auto_clear_requires_full_15s_below_threshold(self):
        for _ in range(3):
            self.fsm.step_sensors(sim.SensorInput(fire_mv=600))
        self.assertEqual(self.fsm.fire_status, sim.FIRE_CONFIRMED)

        # 14.5 seconds (29 ticks after first low tick) -> still locked
        for _ in range(30):
            self.fsm.step_sensors(sim.SensorInput(fire_mv=2800), dt_ms=500)
        self.assertEqual(self.fsm.fire_status, sim.FIRE_CONFIRMED)

        # Next 500 ms reaches 15.0 s -> auto-resets safely
        self.fsm.step_sensors(sim.SensorInput(fire_mv=2800), dt_ms=500)
        self.assertEqual(self.fsm.fire_status, sim.FIRE_NORMAL)
        self.assertTrue(self.fsm.relay[3])

    def test_binary_fire_emergency_and_reset_interlock(self):
        c = self.fsm.c
        # Trigger fire via master binary command while sensor reads high fire (77%)
        self.fsm.step_sensors(sim.SensorInput(fire_mv=700))
        res_emg = self.fsm.handle_mqtt_binary_cmd(bytes([c.commands["IOT_CMD_EMERGENCY"], 10, 0, 1, 0, 0, 0, 0]))
        self.assertTrue(res_emg.accepted)
        self.assertEqual(self.fsm.fire_status, sim.FIRE_CONFIRMED)
        self.assertFalse(self.fsm.relay[3])

        # Binary FIRE_RESET refused while live fire reading still > 60%
        res_bad_rst = self.fsm.handle_mqtt_binary_cmd(bytes([c.commands["IOT_CMD_FIRE_RESET"], 10, 6, 1, 0, 0, 0, 0]))
        self.assertFalse(res_bad_rst.accepted)
        self.assertTrue(res_bad_rst.suppressed_by_safety)
        self.assertFalse(self.fsm.relay[3])

        # Sensor clears -> binary FIRE_RESET succeeds
        self.fsm.step_sensors(sim.SensorInput(fire_mv=2900))
        res_ok_rst = self.fsm.handle_mqtt_binary_cmd(bytes([c.commands["IOT_CMD_FIRE_RESET"], 10, 6, 1, 0, 0, 0, 0]))
        self.assertTrue(res_ok_rst.accepted)
        self.assertEqual(self.fsm.fire_status, sim.FIRE_NORMAL)
        self.assertTrue(self.fsm.relay[3])

    def test_help_button_works_offline_and_triggers_local_alert(self):
        self.fsm.set_mqtt_connected(False)
        self.fsm.step_sensors(sim.SensorInput(help_pressed=True))
        self.assertEqual(self.fsm.light, [True, True, True])
        self.assertEqual(self.fsm.strip_effect, sim.STRIP_EFFECT_ALERT)
        self.assertEqual(len(self.fsm.asr_local_alerts), 1)
        self.assertEqual(self.fsm.asr_local_alerts[0]["type"], "help")
        # Reconnecting flushes queued offline help emergency
        self.fsm.set_mqtt_connected(True)
        self.assertTrue(any("emergency/" in m["topic"] for m in self.fsm.mqtt_outbox))


class OfflineAutonomyAndEnergyTests(unittest.TestCase):
    def test_offline_degradation_preserves_local_safety_and_syncs_on_reconnect(self):
        fsm = sim.GardenSafetyFSM()
        fsm.handle_mqtt_json_cmd('{"device":"auto_mode","action":"set","value":true}')
        fsm.set_mqtt_connected(False)
        outbox_before = len(fsm.mqtt_outbox)

        # Local soil watering works offline
        fsm.step_sensors(sim.SensorInput(soil_mv=2200, fire_mv=2900))
        self.assertTrue(fsm.relay[1])
        self.assertEqual(len(fsm.mqtt_outbox), outbox_before)

        # Local fire fuse trips offline & cuts water pump + safety switch
        for _ in range(3):
            fsm.step_sensors(sim.SensorInput(soil_mv=2200, fire_mv=500))
        self.assertEqual(fsm.fire_status, sim.FIRE_CONFIRMED)
        self.assertFalse(fsm.relay[3])
        self.assertFalse(fsm.relay[1])
        self.assertEqual(len(fsm.asr_local_alerts), 1)
        self.assertEqual(len(fsm.mqtt_outbox), outbox_before)

        # Reconnect flushes announce, energy, and pending offline fire emergency
        fsm.set_mqtt_connected(True)
        topics = [m["topic"] for m in fsm.mqtt_outbox[outbox_before:]]
        self.assertTrue(any("announce/" in t for t in topics))
        self.assertTrue(any("energy/" in t for t in topics))
        self.assertTrue(any("emergency/" in t for t in topics))

    def test_rated_power_energy_consistency_clock_guard_and_honest_methodology(self):
        fsm_real = sim.GardenSafetyFSM(energy_speedup=1)
        fsm_demo = sim.GardenSafetyFSM(energy_speedup=60)
        for inst in (fsm_real, fsm_demo):
            inst.handle_mqtt_json_cmd('{"device":"fan","action":"on"}')       # 35W
            inst.handle_mqtt_json_cmd('{"device":"atomizer","action":"on"}')  # 15W
            for _ in range(60):  # 30 seconds
                inst.step_sensors(sim.SensorInput(), dt_ms=500)

        expected_real = (50.0 / 1000.0) * (30.0 / 3600.0)
        self.assertAlmostEqual(fsm_real.total_kwh, expected_real, places=7)
        self.assertAlmostEqual(fsm_demo.total_kwh, expected_real * 60.0, places=6)

        # Clock-jump guard (> 60 s or <= 0 ms ignored, no corruption)
        snap = fsm_real.total_kwh
        self.assertFalse(fsm_real.update_energy(0))
        self.assertFalse(fsm_real.update_energy(-100))
        self.assertFalse(fsm_real.update_energy(60_001))
        self.assertAlmostEqual(fsm_real.total_kwh, snap, places=9)

        # NVS persistence & reboot recovery preserve cumulative kWh monotonically
        fsm_real.save_energy_to_nvs()
        fsm_real.simulate_reboot_restore_nvs()
        payload = fsm_real.publish_energy_payload()
        self.assertEqual(payload["methodology"], "estimated_rated_power_integration")
        self.assertIs(payload["metering_grade"], False)
        self.assertIn("额定功率", payload["note"])
        self.assertAlmostEqual(
            payload["total_kwh"],
            sum(d["kwh"] for d in payload["devices"].values()),
            places=5,
        )


class FaultInjectionAndReportTests(unittest.TestCase):
    def test_malformed_mqtt_payloads_and_sensor_faults_never_crash_or_corrupt_state(self):
        fsm = sim.GardenSafetyFSM()
        fsm.handle_mqtt_json_cmd('{"device":"auto_mode","action":"set","value":true}')
        before = (list(fsm.light), list(fsm.relay), list(fsm.servo), fsm.fire_status)

        bad_inputs: list[str | bytes] = [
            "",
            b"",
            b"\x80\x81\x82",
            "{not json",
            "[]",
            "123",
            '{"device":123,"action":"on"}',
            '{"device":"fan","action":"explode"}',
            '{"device":"fan","action":"on","x":NaN}',
            '{"device":"fan","action":"on","x":Infinity}',
            '{"device":"strip_light","action":"rgb","value":{"red":-1,"green":0,"blue":0}}',
            '{"device":"strip_light","action":"rgb","value":{"red":10,"green":10,"blue":10,"brightness":150}}',
            '{"device":"auto_mode","action":"set","value":"true"}',
            '{"device":"fan","action":"on","pad":"' + "Z" * 2200 + '"}',
        ]
        for raw in bad_inputs:
            res = fsm.handle_mqtt_json_cmd(raw)
            self.assertFalse(res.accepted, f"malformed payload unexpectedly accepted: {raw!r}")

        self.assertFalse(fsm.handle_mqtt_binary_cmd(b"\x01\x0a").accepted)
        self.assertFalse(fsm.handle_mqtt_binary_cmd(bytes([0x12, 10, 8, 1, 0, 0, 0, 0])).accepted)
        self.assertFalse(fsm.handle_mqtt_binary_cmd(bytes([0xFE, 10, 0, 1, 0, 0, 0, 0])).accepted)

        # Sensor NaN / Inf / negative / over-range / DHT failure
        tele = fsm.step_sensors(
            sim.SensorInput(
                soil_mv=float("nan"),
                fire_mv=-50.0,
                rain_mv=5000.0,
                temperature=float("inf"),
                humidity=float("-inf"),
                dht_valid=False,
            )
        )
        self.assertIsNone(tele["soil_percent"])
        self.assertIsNone(tele["fire_percent"])
        self.assertIsNone(tele["rain_percent"])
        self.assertIsNone(tele["temperature"])
        self.assertIsNone(tele["humidity"])
        # Must be valid RFC-8259 JSON with allow_nan=False
        dumped = json.dumps(tele, allow_nan=False)
        self.assertNotIn("NaN", dumped)
        self.assertNotIn("Infinity", dumped)

        after = (list(fsm.light), list(fsm.relay), list(fsm.servo), fsm.fire_status)
        self.assertEqual(before, after)

    def test_full_demo_cli_and_zero_cdn_html_report(self):
        with tempfile.TemporaryDirectory(prefix="garden_demo_") as tmpdir:
            html_path = Path(tmpdir) / "timeline.html"
            json_path = Path(tmpdir) / "summary.json"
            rc = run_demo.main(["--html-out", str(html_path), "--json-out", str(json_path), "--quiet"])
            self.assertEqual(rc, 0)
            self.assertTrue(html_path.exists())
            self.assertTrue(json_path.exists())

            html_text = html_path.read_text(encoding="utf-8")
            self.assertIn("<!DOCTYPE html>", html_text)
            self.assertGreaterEqual(html_text.count("<svg"), 2)
            for sid in (
                "S1_auto_hysteresis",
                "S2_rain_interlock",
                "S3_fire_fuse_interlock",
                "S4_offline_autonomy",
                "S5_energy_consistency",
                "S6_fault_injection",
            ):
                self.assertIn(sid, html_text)
            self.assertIn("估算口径声明", html_text)
            self.assertIn("metering_grade=false", html_text)

            # Strict zero-CDN check
            self.assertIsNone(re.search(r"https?://", html_text, re.IGNORECASE))
            self.assertNotIn("<script", html_text.lower())

            data = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertTrue(data["all_passed"])
            self.assertEqual(len(data["scenarios"]), 6)
            self.assertGreaterEqual(len(data["suppressed_commands"]), 4)


if __name__ == "__main__":
    unittest.main()
