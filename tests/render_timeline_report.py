"""Zero-CDN offline HTML+SVG scenario replay timeline report for `garden`."""

from __future__ import annotations

import html
from typing import Any


def _esc(val: Any) -> str:
    return html.escape(str(val), quote=True)


def _render_fire_interlock_svg(report: dict[str, Any]) -> str:
    """Plot Fire ADC % vs 60% threshold and actuator Gantt strips for S3."""
    pts = [p for p in report["timeline"] if p["scenario"] == "S3_fire_fuse_interlock"]
    width, height = 940, 340
    pad_l, pad_r, pad_t = 128, 30, 32

    if not pts:
        return f'<svg viewBox="0 0 {width} {height}"></svg>'

    t0 = pts[0]["t_ms"]
    t1 = max(t0 + 1000, pts[-1]["t_ms"])

    def sx(t_ms: int) -> float:
        return pad_l + ((t_ms - t0) / max(t1 - t0, 1)) * (width - pad_l - pad_r)

    parts = [
        f'<svg viewBox="0 0 {width} {height}" class="chart-svg" role="img" aria-label="Fire Fuse Interlock Timeline">',
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="10" fill="#f8fafc" stroke="#cbd5e1"/>',
        f'<text x="{pad_l}" y="20" class="chart-title">场景 S3 · 烟雾/火灾最高优先级熔断与指令压制时间线</text>',
    ]

    # Top subplot: Fire ADC % (y in [36, 136])
    top_y, bot_y = 40, 136

    def sy_fire(pct: float) -> float:
        return bot_y - (max(0.0, min(100.0, pct)) / 100.0) * (bot_y - top_y)

    # 60% fire threshold line
    y_thr = sy_fire(60.0)
    parts.append(
        f'<rect x="{pad_l}" y="{top_y}" width="{width - pad_l - pad_r}" height="{y_thr - top_y:.1f}" fill="#fee2e2" opacity="0.45"/>'
        f'<line x1="{pad_l}" y1="{y_thr:.1f}" x2="{width - pad_r}" y2="{y_thr:.1f}" stroke="#dc2626" stroke-dasharray="6,4" stroke-width="1.5"/>'
        f'<text x="{pad_l - 8}" y="{y_thr + 4:.1f}" text-anchor="end" class="axis-tick">60% 阈值</text>'
        f'<text x="{pad_l - 8}" y="{top_y + 6}" text-anchor="end" class="axis-tick">100%</text>'
        f'<text x="{pad_l - 8}" y="{bot_y + 3}" text-anchor="end" class="axis-tick">0%</text>'
    )

    fire_line_pts = " ".join(
        f"{sx(p['t_ms']):.1f},{sy_fire(p['fire_percent'] if p['fire_percent'] is not None else 0):.1f}"
        for p in pts
    )
    parts.append(f'<polyline points="{fire_line_pts}" fill="none" stroke="#b91c1c" stroke-width="2.4"/>')

    # Mark suppressed commands on timeline
    sup_idx = 0
    for p in pts:
        if p["event"] in ("CMD_SUPPRESSED", "RESET_REJECTED"):
            px = sx(p["t_ms"])
            py = top_y + 16 + (sup_idx % 2) * 18
            sup_idx += 1
            parts.append(
                f'<line x1="{px:.1f}" y1="{top_y}" x2="{px:.1f}" y2="{height - 28}" stroke="#ea580c" stroke-dasharray="3,3" stroke-width="1.2"/>'
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4" fill="#ea580c"/>'
            )

    # Bottom Gantt lanes: Actuator states (y in [162, 304])
    lanes = [
        ("安防总闸 relay[3]", "safety_switch", "#16a34a", "#dc2626"),
        ("水泵 relay[1]", "water_pump", "#2563eb", "#cbd5e1"),
        ("通风扇 relay[0]", "fan", "#0891b2", "#cbd5e1"),
        ("应急红光照明", "strip_light", "#ef4444", "#cbd5e1"),
    ]
    lane_h = 24
    lane_gap = 10
    base_y = 160
    for li, (label, field_name, on_color, off_color) in enumerate(lanes):
        ly = base_y + li * (lane_h + lane_gap)
        parts.append(f'<text x="{pad_l - 8}" y="{ly + 16}" text-anchor="end" class="lane-label">{_esc(label)}</text>')
        for i in range(len(pts)):
            x0 = sx(pts[i]["t_ms"])
            x1 = sx(pts[i + 1]["t_ms"]) if i + 1 < len(pts) else width - pad_r
            w = max(2.0, x1 - x0)
            is_on = bool(pts[i][field_name])
            fill = on_color if is_on else off_color
            parts.append(f'<rect x="{x0:.1f}" y="{ly}" width="{w:.1f}" height="{lane_h}" fill="{fill}" opacity="0.88"/>')

    # Time axis footer
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        tm = int(t0 + frac * (t1 - t0))
        px = sx(tm)
        parts.append(f'<text x="{px:.1f}" y="{height - 10}" text-anchor="middle" class="axis-tick">+{(tm - t0) / 1000.0:.1f}s</text>')

    parts.append(
        f'<text x="{width - pad_r}" y="{top_y + 12}" text-anchor="end" class="annot">橙色虚线 = 火灾熔断期间被硬拦截的越权/普通指令</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


def _render_energy_svg(energy_demo: dict[str, Any]) -> str:
    """Horizontal bar chart of 6-device rated-power energy breakdown."""
    width, height = 940, 220
    pad_l, pad_r, pad_t = 165, 120, 36
    devices = energy_demo["devices"]
    names_zh = {
        "corridor_light": "西庭灯 (10W)",
        "strip_light": "庭院灯带 (15W)",
        "veg_light": "长廊灯 (12W)",
        "fan": "通风扇 (35W)",
        "water_pump": "水泵 (25W)",
        "atomizer": "雾化器 (15W)",
    }
    max_kwh = max(0.0001, max(d["kwh"] for d in devices.values()))
    bar_w_max = width - pad_l - pad_r

    parts = [
        f'<svg viewBox="0 0 {width} {height}" class="chart-svg" role="img" aria-label="Rated Power Energy Breakdown">',
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="10" fill="#f8fafc" stroke="#cbd5e1"/>',
        f'<text x="{pad_l}" y="22" class="chart-title">场景 S5 · 6 路设备额定功率能耗积分估算（合计 {energy_demo["total_kwh"]:.6f} kWh · 1x 真实口径）</text>',
    ]
    colors = ["#0f766e", "#2563eb", "#7c3aed", "#d97706", "#0891b2", "#059669"]
    for idx, (dev_id, info) in enumerate(devices.items()):
        y = pad_t + idx * 28
        bw = (info["kwh"] / max_kwh) * bar_w_max if info["kwh"] > 0 else 2.0
        parts.append(
            f'<text x="{pad_l - 10}" y="{y + 15}" text-anchor="end" class="lane-label">{_esc(names_zh.get(dev_id, dev_id))}</text>'
            f'<rect x="{pad_l}" y="{y + 3}" width="{bw:.1f}" height="16" rx="4" fill="{colors[idx % len(colors)]}" opacity="0.85"/>'
            f'<text x="{pad_l + bw + 8:.1f}" y="{y + 15}" class="axis-tick">{info["kwh"]:.6f} kWh</text>'
        )
    parts.append("</svg>")
    return "\n".join(parts)


def render_timeline_html(report: dict[str, Any]) -> str:
    """Render a zero-CDN standalone offline HTML+SVG scenario replay report."""
    scenarios = report["scenarios"]
    fault_checks = report["fault_checks"]
    suppressed = report["suppressed_commands"]
    energy = report["energy_demo"]
    timeline = report["timeline"]

    pass_cnt = sum(1 for s in scenarios if s["passed"])
    fault_pass = sum(1 for f in fault_checks if f["rejected_safely"])

    scenario_rows = []
    for s in scenarios:
        badge = '<span class="badge ok">PASS</span>' if s["passed"] else '<span class="badge fail">FAIL</span>'
        scenario_rows.append(
            f"<tr><td><code>{_esc(s['id'])}</code></td>"
            f"<td><strong>{_esc(s['title'])}</strong></td>"
            f"<td>{_esc(s['summary'])}</td>"
            f"<td>{badge}</td></tr>"
        )

    fault_rows = []
    for f in fault_checks:
        badge = '<span class="badge ok">SAFE</span>' if f["rejected_safely"] else '<span class="badge fail">LEAK</span>'
        fault_rows.append(
            f"<tr><td><code>{_esc(f['case'])}</code></td>"
            f"<td><code>{_esc(f['channel'])}</code></td>"
            f"<td><code>{_esc(f['reason'])}</code></td>"
            f"<td>{badge}</td></tr>"
        )

    timeline_rows = []
    for pt in timeline:
        fire_badge = (
            '<span class="badge fail">FIRE_CONFIRMED</span>'
            if pt["fire_status"] == 2
            else ('<span class="badge warn">WARNING</span>' if pt["fire_status"] == 1 else '<span class="badge ok">NORMAL</span>')
        )
        net_badge = "ONLINE" if pt["mqtt_connected"] else "OFFLINE-AUTONOMY"
        timeline_rows.append(
            "<tr>"
            f"<td>{pt['t_ms'] / 1000.0:.1f}s</td>"
            f"<td><code>{_esc(pt['scenario'])}</code></td>"
            f"<td><strong>{_esc(pt['event'])}</strong></td>"
            f"<td>{_esc(pt['detail'])}</td>"
            f"<td>{fire_badge}</td>"
            f"<td>{'通' if pt['safety_switch'] else '断'} / {'开' if pt['water_pump'] else '关'} / {'开' if pt['fan'] else '关'} / {pt['rain_shelter_deg']}°</td>"
            f"<td><code>{net_badge}</code></td>"
            "</tr>"
        )

    fire_svg = _render_fire_interlock_svg(report)
    energy_svg = _render_energy_svg(energy)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>garden · 智慧庭院安全状态机与故障注入离线回放报告</title>
<style>
  :root {{
    --bg: #f1f5f9;
    --card: #ffffff;
    --ink: #0f172a;
    --muted: #475569;
    --border: #cbd5e1;
    --accent: #0f766e;
    --ok-bg: #dcfce7;
    --ok-fg: #166534;
    --warn-bg: #fef3c7;
    --warn-fg: #92400e;
    --fail-bg: #fee2e2;
    --fail-fg: #991b1b;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 24px;
    background: var(--bg);
    color: var(--ink);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
    line-height: 1.5;
  }}
  .wrap {{ max-width: 1060px; margin: 0 auto; }}
  header {{
    background: #0f172a;
    color: #f8fafc;
    padding: 22px 26px;
    border-radius: 12px;
    margin-bottom: 18px;
  }}
  header h1 {{ margin: 0 0 6px 0; font-size: 21px; }}
  header p {{ margin: 0; color: #cbd5e1; font-size: 13px; }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
    gap: 12px;
    margin-bottom: 18px;
  }}
  .kpi {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 14px 16px;
  }}
  .kpi .label {{ font-size: 12px; color: var(--muted); }}
  .kpi .val {{ font-size: 22px; font-weight: 700; color: var(--accent); margin-top: 4px; }}
  .kpi .sub {{ font-size: 11px; color: var(--muted); margin-top: 2px; }}
  .callout {{
    background: #fffbeb;
    border: 1px solid #fcd34d;
    border-left: 4px solid #d97706;
    border-radius: 8px;
    padding: 10px 14px;
    font-size: 12.5px;
    margin-bottom: 14px;
  }}
  section {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 18px 20px;
    margin-bottom: 18px;
  }}
  section h2 {{ margin: 0 0 12px 0; font-size: 16px; }}
  .chart-svg {{ width: 100%; height: auto; display: block; }}
  .axis-tick {{ font-size: 10.5px; fill: #475569; }}
  .lane-label {{ font-size: 11.5px; fill: #0f172a; font-weight: 600; }}
  .annot {{ font-size: 10.5px; fill: #9a3412; font-weight: 600; }}
  .chart-title {{ font-size: 12.5px; fill: #0f172a; font-weight: 700; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
  th, td {{ border-bottom: 1px solid #e2e8f0; padding: 8px 10px; text-align: left; vertical-align: top; }}
  th {{ background: #f8fafc; color: #334155; font-weight: 600; }}
  .badge {{
    display: inline-block;
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 700;
    white-space: nowrap;
  }}
  .badge.ok {{ background: var(--ok-bg); color: var(--ok-fg); }}
  .badge.warn {{ background: var(--warn-bg); color: var(--warn-fg); }}
  .badge.fail {{ background: var(--fail-bg); color: var(--fail-fg); }}
  code {{
    background: #f1f5f9;
    padding: 1px 5px;
    border-radius: 4px;
    font-family: Consolas, "Courier New", monospace;
    font-size: 11.5px;
  }}
  footer {{ text-align: center; font-size: 11.5px; color: var(--muted); margin-top: 12px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>garden · 智慧庭院安全状态机与故障注入离线回放报告</h1>
    <p>固件头文件单真源同步 · 火灾最高优先级硬熔断 · 断网本地自治 · 畸形载荷与传感器 NaN/超量程注入（零 CDN 离线版）</p>
  </header>

  <div class="kpi-grid">
    <div class="kpi">
      <div class="label">核心业务契约场景</div>
      <div class="val">{pass_cnt} / {len(scenarios)}</div>
      <div class="sub">滞回联动 / 降雨联锁 / 火灾熔断 / 断网自治 / 能耗 / 容错</div>
    </div>
    <div class="kpi">
      <div class="label">火灾熔断压制越权指令</div>
      <div class="val">{len(suppressed)} 次</div>
      <div class="sub">FIRE_CONFIRMED 态硬拦截合闸/启泵/全开/火中复位</div>
    </div>
    <div class="kpi">
      <div class="label">故障注入安全隔离</div>
      <div class="val">{fault_pass} / {len(fault_checks)}</div>
      <div class="sub">畸形 JSON / 截断二进制 / 传感器 NaN 与超量程</div>
    </div>
    <div class="kpi">
      <div class="label">能耗计量口径声明</div>
      <div class="val">额定功率估算</div>
      <div class="sub">metering_grade=false · 非计量级电表</div>
    </div>
  </div>

  <section>
    <h2>1. 火灾最高优先级熔断与指令拦截回放图</h2>
    {fire_svg}
  </section>

  <section>
    <h2>2. 核心业务与安全契约 6 大场景验收矩阵</h2>
    <table>
      <thead>
        <tr><th>场景编号</th><th>验证主题</th><th>实测结论</th><th>判定</th></tr>
      </thead>
      <tbody>{"".join(scenario_rows)}</tbody>
    </table>
  </section>

  <section>
    <h2>3. 额定功率能耗估算明细（诚实口径标注）</h2>
    <div class="callout">
      <strong>估算口径声明：</strong>{_esc(energy["note"])}
      （固件常量 <code>ENERGY_DEMO_SPEEDUP={report["contract"]["energy_demo_speedup"]}</code> 仅用于演示加速，
      本验证表采用 <code>speedup_factor={energy["speedup_factor"]}</code> 物理真实时间口径）。
    </div>
    {energy_svg}
  </section>

  <section>
    <h2>4. 非法 MQTT 载荷与传感器故障注入隔离矩阵</h2>
    <table>
      <thead>
        <tr><th>注入用例</th><th>输入通道</th><th>处理结果码</th><th>判定</th></tr>
      </thead>
      <tbody>{"".join(fault_rows)}</tbody>
    </table>
  </section>

  <section>
    <h2>5. 关键安全与联动事件时间线（共 {len(timeline)} 条）</h2>
    <table>
      <thead>
        <tr><th>时刻</th><th>场景</th><th>事件</th><th>详情</th><th>火灾状态</th><th>总闸/水泵/风扇/雨棚</th><th>网络态</th></tr>
      </thead>
      <tbody>{"".join(timeline_rows)}</tbody>
    </table>
  </section>

  <footer>
    garden Offline Safety FSM &amp; Fault-Injection Verification Suite · Pure Python + Inline SVG · Zero External CDN
  </footer>
</div>
</body>
</html>
"""
