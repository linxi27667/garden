# garden · 小智智慧庭院

[![SoC](https://img.shields.io/badge/ESP--IDF-ESP32--S3_Master%2FSlave-E7352C.svg)](#) [![AIoT](https://img.shields.io/badge/AIoT-MQTT_%7C_MCP_%7C_Local_Safety-2E8B57.svg)](#)

基于 **ESP32-S3 小智语音主机** + **ESP32-S3 庭院从机** + **MQTT / MCP / WS2812B** 的智慧庭院系统（论文项目：「云亭智联」AIoT 智慧庭院）。

> 主机负责智能交互，从机负责实时执行与本地安全闭环。

## 系统架构图

```mermaid
flowchart TB
  U[用户语音 / Web 面板 / App]
  U --> H

  subgraph H["小智主机 ESP32-S3"]
    VOICE[唤醒 · ASR · TTS]
    MCP[MCP self.garden.*]
    IOT[MQTT IoT 控制器]
    ALARM[蜂鸣器告警 / 事件播报]
    VOICE --> MCP --> IOT
    IOT --> ALARM
  end

  BROKER["MQTT Broker\nmqtt://…:1883 · ws://…:9001"]

  subgraph S["庭院从机 gardenslave"]
    RX[MQTT 收发 / 心跳]
    ACT[GPIO · 继电器 · 舵机 · WS2812B]
    SEN[土壤 · 雨滴 · DHT11 · 火灾 · 求助]
    AUTO[自动模式 / 本地熔断]
    ENG[能耗积分 · NVS]
    RX --> ACT
    SEN --> AUTO --> ACT
    ACT --> ENG
  end

  H <-->|Wi-Fi MQTT| BROKER
  S <-->|Wi-Fi MQTT| BROKER
  WEB[web/ 控制面板] <--> BROKER
  ACT --> LOAD[灯带 / 通风扇 / 水泵 / 雾化 / 遮雨棚 / 安防闸]
```

## 功能框图

```mermaid
flowchart LR
  subgraph Manual["手动 / 语音"]
    MCP2[MCP 高层工具] --> DEV[单设备控制]
    MCP2 --> SCENE[成语意境场景 ×7]
  end

  subgraph Auto["自动模式"]
    SOIL[土壤湿度] --> PUMP[浇水]
    DHT[DHT11] --> FAN[通风 / 雾化]
    RAIN[雨滴] --> ROOF[遮雨棚 + 雨天灯效]
  end

  subgraph Safety["本地安全"]
    FIRE[火灾 ADC 连续阈值] --> CUT[切电闸 + 警示灯效]
    HELP[求助按钮] --> EMG[emergency + 主机播报]
  end

  Manual --> BUS[MQTT 统一总线]
  Auto --> BUS
  Safety --> BUS
  BUS --> UI[Web / 聊天转发 / 能耗上报]
```

## 设计原则

- 主机不直接接庭院负载；执行器全部在从机
- 安全事件（火灾等）在从机本地闭环，不依赖云端
- 场景管氛围灯效，自动模式管继电器设备，二者正交
- MQTT 是主机、从机、Web、后续 App 的统一协议总线
- MCP 保留高层 `self.garden.*`，降低大模型选错工具概率

## 仓库结构

| 路径 | 说明 |
|------|------|
| `main/` | 小智主机：语音、MCP、garden 工具、MQTT 控制器 |
| `slave/gardenslave/` | 庭院从机：执行器、传感器、自动与能耗 |
| `shared/mqtt_iot_protocol.h` | 主从共用 Topic / 命令码 |
| `web/` | 静态 MQTT.js 调试页面与 `control-panel/` 控制中心 |
| `test_mqtt_*.py` / `*.mjs` / `test_port.js` | MQTT 协议联调、模拟器与连通性自测脚本 |
| `tests/` | 零依赖离线安全状态机、故障注入回归套件与 HTML+SVG 回放 CLI |
| `论文.md` / `演示流程.md` | 论文正稿与现场演示流程脚本 |
| `MCU_ENERGY_PROTOCOL(1).md` | 从机能耗计量与 NVS/MQTT 上报协议 |

## 能力速览

| 能力 | 说明 |
|------|------|
| 语音控制 | `self.garden.*` MCP |
| 意境场景 | 七种成语场景 + 灯效 |
| 自动联动 | 浇水 / 通风雾化 / 遮雨棚 |
| 火灾熔断 | 从机 ADC 连续超阈值本地切断 |
| 求助告警 | 按钮 → MQTT emergency + 主机播报 |
| 能耗追踪 | 功率×时间积分，NVS + MQTT |

## 快速配置

1. **Wi-Fi 与 MQTT Broker（固件烧录前配置）**
   - 主机：`main/APP/Src/app_wifi.c`（`ROUTER_SSID` / `ROUTER_PASSWORD`）与 `main/APP/Src/iot_controller.c`（`IOT_MQTT_BROKER_URI`）
   - 从机：`slave/gardenslave/main/APP/Src/app_wifi.c`（与主机同网段 SSID/密码）与 `slave/gardenslave/main/APP/Src/mqtt_receive.c`（`MQTT_BROKER_URI`）
   - 也支持通过编译宏 `#define` 注入，避免将真实凭据提交到代码仓。

2. **Web 控制中心（`web/control-panel/`）**

```bash
cd web/control-panel
npm install
PANEL_PASSWORD="<your-panel-password>" MQTT_BROKER="mqtt://<your-mqtt-broker>" node server.js
```

3. **协议联调脚本（仓库根目录）**

- Node.js 测试：`MQTT_BROKER_URL="mqtt://127.0.0.1:1883" node test_mqtt_iot.mjs`（同样适用于 `test_mqtt_monitor.mjs`、`test_mqtt_simulator.mjs`）
- 端口检测：`MQTT_HOST="127.0.0.1" MQTT_PORT=1883 node test_port.js`
- Python 自动化模拟：`MQTT_BROKER="127.0.0.1" python test_mqtt_auto.py`

4. **离线安全状态机回归与 10 秒演示回放（零外部依赖，无需 Broker）**

```bash
# 运行全部安全状态机与故障注入离线单元测试
python -m unittest discover -s tests -v

# 一键演练 6 大场景并生成零 CDN 离线 HTML+SVG 时间线回放报告
python tests/run_demo.py --html-out garden_safety_timeline.html
```

## 远程

```text
origin → https://github.com/linxi27667/garden.git
```
