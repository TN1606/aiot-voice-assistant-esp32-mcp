# -*- coding: utf-8 -*-
"""
Sinh bộ dữ liệu hội thoại AIoT tiếng Việt (chuẩn phần cứng thật Board 2: DHT22 + BH1750)
và 03 MCP Tools theo Phiếu giao đề tài mới, đồng bộ SYSTEM_PROMPT từ 1_Brain_MCP/mcp_server.py.

Hỗ trợ sinh quy mô lớn (--total 4000 mặc định cho train qua đêm) với nhiều biến thể:
- Ngôn ngữ tự nhiên vùng miền & câu bị lệch âm STT Whisper (ví dụ 'như đồ', 'đo âm', 'lắc', ...)
- Tham số động (nhiệt độ, độ ẩm, lux, chu kỳ 1..120s, ngưỡng cảnh báo)
- Từ chối thiết bị chấp hành không có trên mạch (LED, quạt, relay, bơm, còi, máy lạnh, rèm...)
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys

sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BRAIN_DIR = os.path.abspath(os.path.join(BASE_DIR, "..", "1_Brain_MCP"))
if BRAIN_DIR not in sys.path:
    sys.path.insert(0, BRAIN_DIR)

try:
    from mcp_server import SYSTEM_PROMPT  # đồng bộ 100% prompt lúc suy luận
except Exception:
    SYSTEM_PROMPT = (
        "Bạn là Trợ lý AIoT HUTECH kết nối với Nút 2 (ESP32-DevKitC-1 gắn DHT22 và BH1750, chưa gắn LED/Relay). "
        "Hãy gọi đúng MCP Tool ('read_sensor_data', 'query_node_status', 'set_monitoring_mode') và trả lời ngắn gọn tiếng Việt (<25 từ)."
    )


def build_samples(total: int, seed: int = 42) -> list[dict]:
    rng = random.Random(seed)
    samples: list[dict] = []

    polite_prefixes = [
        "",
        "",
        "Em ơi ",
        "Trợ lý ơi ",
        "Alo bot, ",
        "Nhờ bạn ",
        "Cho anh hỏi ",
        "Cho mình hỏi ",
        "Kiểm tra giùm ",
        "Ê máy ơi ",
        "Bot ơi ",
    ]
    polite_suffixes = ["", "", "?", " nhé?", " giúp mình?", " với ạ?", " giùm tôi", " ngay đi"]

    # ==========================================================
    # 1. READ_SENSOR_DATA (~32%) — ĐA DẠNG CÂU HỎI & LỆCH ÂM STT
    # ==========================================================
    temp_queries = [
        "nhiệt độ phòng bao nhiêu",
        "nhiệt độ phòng hiện tại bao nhiêu",
        "trời nóng không",
        "trong phòng có nóng quá không",
        "nhiệt độ hiện tại",
        "đo nhiệt độ DHT22",
        "phòng bao nhiêu độ C",
        "xem nhiệt độ giúp tôi",
        "giờ trong phòng mấy độ rồi",
        "bây giờ bao nhiêu độ",
        "ngoài kia hay trong phòng bao nhiêu độ",
        "nhiệt độ đang là mấy độ",
        # Biến thể lệch âm Faster-Whisper thực địa
        "như đồ hiện tại đây bao nhiêu",
        "như đồ hiện tại bao nhiêu",
        "như đồ phòng mấy độ rồi",
        "nhiều độ phòng hiện tại",
        "nhiệt đụ bây giờ bao nhiêu",
        "đo nhật độ giúp mình",
        "máy độ rồi bạn ơi",
    ]
    hum_queries = [
        "độ ẩm phòng bao nhiêu",
        "độ ẩm không khí bao nhiêu phần trăm",
        "không khí ẩm không",
        "đo độ ẩm giúp mình",
        "độ ẩm DHT22 hiện tại",
        "phòng có bị khô hay ẩm không",
        "kiểm tra độ ẩm không khí",
        "độ ẩm bao nhiêu phần trăm rồi",
        "xem giúp độ ẩm trong phòng",
        # Biến thể lệch âm STT
        "đo âm hiện tại bao nhiêu",
        "độ âm phòng mấy phần trăm",
        "đo âm không khí giúp tôi",
        "không khí có bị nồm ẩm không",
    ]
    light_queries = [
        "ánh sáng trong phòng bao nhiêu lux",
        "độ sáng hiện tại",
        "cường độ ánh sáng hiện tại là bao nhiêu",
        "đo cảm biến BH1750",
        "trong phòng sáng hay tối",
        "cường độ ánh sáng bao nhiêu",
        "kiểm tra lux ánh sáng",
        "phòng đủ sáng chưa",
        "ánh sáng có bị dưới ngưỡng tối thiểu không",
        # Biến thể lệch âm STT
        "anh sáng hiện tại bao nhiêu",
        "ánh sáng bao nhiêu lắc rồi",
        "bê hát 1750 đo được mấy lắc",
        "độ sáng phòng bao nhiêu lúc",
    ]
    all_queries = [
        "đọc toàn bộ cảm biến",
        "thông số môi trường hiện tại",
        "tình hình nhiệt độ độ ẩm ánh sáng thế nào",
        "kiểm tra cảm biến board 2",
        "cho xem đầy đủ nhiệt độ độ ẩm và ánh sáng",
        "báo cáo thông số phòng ngay",
        "đọc cả DHT22 và BH1750",
        "tổng hợp số liệu môi trường giúp anh",
        "phòng giờ nhiệt độ độ ẩm ánh sáng sao rồi",
        "cập nhật tất cả thông số board 2 đi",
    ]

    n_read_rounds = max(1, round((total * 0.22) / 4))
    for _ in range(n_read_rounds):
        t_val = round(rng.uniform(19.5, 38.5), 1)
        h_val = round(rng.uniform(40.0, 92.0), 1)
        l_val = rng.randint(0, 850)

        batches = [
            (
                "temperature",
                rng.choice(temp_queries),
                {"status": "success", "data": {"sensor": "DHT22", "temperature": t_val, "unit": "°C"}},
                rng.choice([
                    f"Nhiệt độ hiện tại là {t_val}°C.",
                    f"Phòng đang ở mức {t_val}°C ạ.",
                    f"Cảm biến DHT22 đo được {t_val}°C.",
                ]),
            ),
            (
                "humidity",
                rng.choice(hum_queries),
                {"status": "success", "data": {"sensor": "DHT22", "humidity": h_val, "unit": "%"}},
                rng.choice([
                    f"Độ ẩm hiện tại là {h_val}%.",
                    f"Độ ẩm không khí đang ở mức {h_val}% ạ.",
                    f"DHT22 ghi nhận độ ẩm {h_val}%.",
                ]),
            ),
            (
                "light",
                rng.choice(light_queries),
                {"status": "success", "data": {"sensor": "BH1750", "light": l_val, "unit": "Lux"}},
                rng.choice([
                    f"Cường độ ánh sáng hiện là {l_val} lux.",
                    f"Cảm biến BH1750 đo được {l_val} lux ạ.",
                ]),
            ),
            (
                "all",
                rng.choice(all_queries),
                {
                    "status": "success",
                    "data": {"DHT22": {"temperature": t_val, "humidity": h_val}, "BH1750": {"light": l_val}},
                },
                f"Nhiệt độ {t_val}°C, độ ẩm {h_val}%, ánh sáng {l_val} lux ạ.",
            ),
        ]
        for stype, base_q, tool_out, resp in batches:
            q = f"{rng.choice(polite_prefixes)}{base_q}{rng.choice(polite_suffixes)}".strip()
            samples.append({
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": q},
                    {
                        "role": "assistant",
                        "tool_calls": [{
                            "type": "function",
                            "function": {"name": "read_sensor_data", "arguments": json.dumps({"sensor_type": stype})},
                        }],
                    },
                    {"role": "tool", "content": json.dumps(tool_out, ensure_ascii=False)},
                    {"role": "assistant", "content": resp},
                ]
            })

    # ==========================================================
    # 1B. SUY LUẬN NGỮ CẢNH MÔI TRƯỜNG GIÁN TIẾP (~20%)
    # ==========================================================
    indirect_light_q = [
        "Phòng hiện tại đọc sách được không",
        "Ánh sáng thế này ngồi học bài có hại mắt không",
        "Đủ sáng để làm việc với tài liệu giấy không",
        "Tầm sáng này có cần bật thêm đèn bàn để đọc sách không",
        "Trong phòng hiện giờ có quá tối để viết bài không",
        "Mức sáng này quay video hay chụp tài liệu ổn không",
    ]
    indirect_hum_q = [
        "Không khí trong phòng có dễ bị ẩm mốc đồ không",
        "Để thiết bị điện tử hay sách vở trong phòng này có bị ẩm không",
        "Độ ẩm này phơi đồ trong phòng có lâu khô không",
        "Không khí thế này có bị khô da hay hanh quá không",
        "Phòng có nguy cơ nồm ẩm mốc tường không",
    ]
    indirect_temp_q = [
        "Ngồi trong phòng lúc này có cần mặc thêm áo khoác không",
        "Nhiệt độ phòng hiện tại có nóng bức quá để làm việc không",
        "Không khí phòng thế này có mát mẻ dễ chịu không",
        "Trẻ nhỏ ở trong phòng tầm nhiệt này có ổn không",
        "Có cần mở quạt cho bớt oi bức không",
    ]
    indirect_all_q = [
        "Ngủ trong phòng này lúc này có thoải mái không",
        "Không gian phòng hiện tại ngồi học lâu có dễ chịu không",
        "Đánh giá giúp mình xem phòng bây giờ có phù hợp nghỉ ngơi không",
        "Điều kiện phòng lúc này có tốt cho sức khỏe không",
        "Tình hình phòng giờ có cần điều chỉnh gì không",
    ]

    n_indirect_rounds = max(1, round((total * 0.20) / 4))
    for _ in range(n_indirect_rounds):
        band = rng.choice(["low", "mid", "high"])
        if band == "low":
            lv = rng.randint(15, 160)
            l_ans = f"Ánh sáng hiện chỉ {lv} lux, hơi tối để đọc sách, bạn nên bật thêm đèn bàn cho đỡ mỏi mắt nhé."
        elif band == "mid":
            lv = rng.randint(170, 280)
            l_ans = f"Cường độ sáng đang ở mức {lv} lux, đọc tạm ổn nhưng bạn nên bật thêm đèn nếu đọc sách lâu."
        else:
            lv = rng.randint(310, 820)
            l_ans = f"Ánh sáng hiện đạt {lv} lux, đủ sáng và phù hợp để đọc sách hoặc học bài ạ."

        h_band = rng.choice(["high", "dry", "ok"])
        if h_band == "high":
            hv = round(rng.uniform(76.0, 93.0), 1)
            h_ans = f"Độ ẩm hiện tại khá cao ({hv}%), dễ gây ẩm mốc đồ đạc, bạn nên bật hút ẩm hoặc mở thoáng phòng nhé."
        elif h_band == "dry":
            hv = round(rng.uniform(25.0, 38.0), 1)
            h_ans = f"Độ ẩm chỉ còn {hv}%, không khí hơi khô nên bạn chú ý uống đủ nước nhé."
        else:
            hv = round(rng.uniform(45.0, 70.0), 1)
            h_ans = f"Độ ẩm hiện ở mức {hv}%, khá cân bằng nên khó bị ẩm mốc hay khô da ạ."

        t_band = rng.choice(["hot", "cool", "ok"])
        if t_band == "hot":
            tv = round(rng.uniform(30.5, 37.5), 1)
            t_ans = f"Nhiệt độ phòng đang là {tv}°C, hơi nóng bức nên bạn có thể mở thêm quạt hoặc làm mát cho dễ chịu."
        elif t_band == "cool":
            tv = round(rng.uniform(16.0, 20.5), 1)
            t_ans = f"Phòng hiện khá mát ({tv}°C), hơi se lạnh nên bạn có thể khoác thêm áo mỏng nhé."
        else:
            tv = round(rng.uniform(23.0, 28.5), 1)
            t_ans = f"Nhiệt độ hiện tại là {tv}°C, rất mát mẻ và dễ chịu, không cần mặc áo khoác đâu ạ."

        a_band = rng.choice(["comfy_dark", "bright", "hot_humid"])
        if a_band == "comfy_dark":
            tv2 = round(rng.uniform(24.0, 27.5), 1)
            hv2 = round(rng.uniform(50.0, 68.0), 1)
            lv2 = rng.randint(0, 25)
            a_ans = f"Nhiệt độ {tv2}°C, độ ẩm {hv2}% và ánh sáng dịu {lv2} lux, rất thoải mái để ngủ hoặc nghỉ ngơi ạ."
        elif a_band == "bright":
            tv2 = round(rng.uniform(24.5, 28.0), 1)
            hv2 = round(rng.uniform(50.0, 70.0), 1)
            lv2 = rng.randint(150, 480)
            a_ans = f"Nhiệt độ {tv2}°C và độ ẩm {hv2}% khá ổn, nhưng ánh sáng đang {lv2} lux hơi gắt nếu bạn định đi ngủ."
        else:
            tv2 = round(rng.uniform(29.2, 35.0), 1)
            hv2 = round(rng.uniform(76.0, 90.0), 1)
            lv2 = rng.randint(10, 250)
            a_ans = f"Nhiệt độ {tv2}°C kèm độ ẩm cao {hv2}% (ánh sáng {lv2} lux) nên phòng hơi oi ẩm, bạn nên thông gió hoặc làm mát trước khi ngủ."

        indirect_batches = [
            ("light", rng.choice(indirect_light_q), {"status": "success", "data": {"sensor": "BH1750", "light": lv, "unit": "Lux"}}, l_ans),
            ("humidity", rng.choice(indirect_hum_q), {"status": "success", "data": {"sensor": "DHT22", "humidity": hv, "unit": "%"}}, h_ans),
            ("temperature", rng.choice(indirect_temp_q), {"status": "success", "data": {"sensor": "DHT22", "temperature": tv, "unit": "°C"}}, t_ans),
            ("all", rng.choice(indirect_all_q), {"status": "success", "data": {"DHT22": {"temperature": tv2, "humidity": hv2}, "BH1750": {"light": lv2}}}, a_ans),
        ]
        for stype, base_q, tool_out, resp in indirect_batches:
            q = f"{rng.choice(polite_prefixes)}{base_q}{rng.choice(polite_suffixes)}".strip()
            samples.append({
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": q},
                    {
                        "role": "assistant",
                        "tool_calls": [{
                            "type": "function",
                            "function": {"name": "read_sensor_data", "arguments": json.dumps({"sensor_type": stype})},
                        }],
                    },
                    {"role": "tool", "content": json.dumps(tool_out, ensure_ascii=False)},
                    {"role": "assistant", "content": resp},
                ]
            })

    # ==========================================================
    # 2. QUERY_NODE_STATUS (~14%)
    # ==========================================================
    status_variants = [
        (
            "all",
            [
                "Kiểm tra trạng thái nút cảm biến Board 2",
                "Board 2 hoạt động ổn không",
                "Xem tổng quan trạng thái Nút 2",
                "Nút cảm biến có bình thường không",
                "Tình trạng nút esp32-node-02 sao rồi",
            ],
            lambda rssi, mode, iv, tmax, lmin: (
                {"node_id": "esp32-node-02", "online": True, "rssi": rssi, "mode": mode, "interval_s": iv},
                f"Nút 2 đang online (Wi-Fi {rssi} dBm), chế độ {mode} mỗi {iv}s ạ.",
            ),
        ),
        (
            "connection",
            [
                "Board 2 có đang online không",
                "Kiểm tra kết nối Wi-Fi và MQTT của Board 2",
                "Nút 2 còn kết nối mạng không vậy",
                "Xem sóng Wi-Fi của nút cảm biến",
                "Board 2 có bị mất kết nối không",
                "Kiểm tra node cảm biến có còn online không",
            ],
            lambda rssi, mode, iv, tmax, lmin: (
                {"node_id": "esp32-node-02", "online": True, "ip": "192.168.1.18", "rssi_dbm": rssi},
                f"Board 2 đang online tại 192.168.1.18, sóng Wi-Fi {rssi} dBm ạ.",
            ),
        ),
        (
            "monitoring",
            [
                "Hệ thống đang chạy chế độ giám sát nào vậy",
                "Chu kỳ gửi dữ liệu cảm biến hiện tại là bao nhiêu giây",
                "Kiểm tra cấu hình ngưỡng cảnh báo hiện tại",
                "Nút 2 đang đo nhanh hay bình thường",
                "Ngưỡng nhiệt độ và ánh sáng cảnh báo đang đặt bao nhiêu",
            ],
            lambda rssi, mode, iv, tmax, lmin: (
                {"mode": mode, "interval_s": iv, "temp_max": tmax, "lux_min": lmin},
                f"Đang chạy chế độ {mode}, chu kỳ {iv}s, ngưỡng nhiệt {int(tmax)}°C ạ.",
            ),
        ),
        (
            "hardware",
            [
                "Board 2 đang gắn những cảm biến gì",
                "Nút cảm biến có thiết bị ngoại vi nào",
                "Phần cứng trên Board 2 gồm những gì",
                "Board 2 có gắn đèn LED hay relay không",
                "Nút 2 hỗ trợ đọc cảm biến nào vậy",
            ],
            lambda rssi, mode, iv, tmax, lmin: (
                {
                    "node_id": "esp32-node-02",
                    "sensors_attached": ["DHT22 (nhiệt độ, độ ẩm)", "BH1750 (ánh sáng lux)"],
                    "actuators_attached": [],
                },
                "Board 2 chỉ có cảm biến DHT22 và BH1750, chưa gắn LED hay relay ạ.",
            ),
        ),
    ]

    n_status_rounds = max(1, round((total * 0.14) / len(status_variants)))
    for _ in range(n_status_rounds):
        for info_type, q_list, builder in status_variants:
            rssi = rng.randint(-68, -28)
            mode, iv = rng.choice([("normal", 5), ("continuous", 2), ("eco", 30), ("alert", 5)])
            tmax = float(rng.choice([32, 34, 35, 36]))
            lmin = float(rng.choice([30, 50, 80, 100]))
            out, resp = builder(rssi, mode, iv, tmax, lmin)
            q = f"{rng.choice(polite_prefixes)}{rng.choice(q_list)}{rng.choice(polite_suffixes)}".strip()
            samples.append({
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": q},
                    {
                        "role": "assistant",
                        "tool_calls": [{
                            "type": "function",
                            "function": {"name": "query_node_status", "arguments": json.dumps({"info_type": info_type})},
                        }],
                    },
                    {"role": "tool", "content": json.dumps({"status": "success", "data": out}, ensure_ascii=False)},
                    {"role": "assistant", "content": resp},
                ]
            })

    # ==========================================================
    # 3. SET_MONITORING_MODE (~16%) — ĐA DẠNG THAM SỐ ĐỘNG
    # ==========================================================
    n_mode_rounds = max(1, round((total * 0.16) / 4))
    for _ in range(n_mode_rounds):
        tmax = float(rng.choice([29, 30, 31, 32, 33, 34, 35, 36, 38, 40]))
        hmax = float(rng.choice([75, 80, 85]))
        lmin = float(rng.choice([30, 50, 80, 100]))
        a_iv = rng.choice([2, 3, 5])
        alert_args = {"mode": "alert", "interval_s": a_iv, "temp_max": tmax, "hum_max": hmax, "lux_min": lmin}
        alert_q = rng.choice([
            f"Chuyển sang chế độ cảnh báo nhiệt độ tối đa {int(tmax)} độ mỗi {a_iv} giây",
            f"Đặt ngưỡng cảnh báo nhiệt {int(tmax)} độ ẩm {int(hmax)}% sáng tối thiểu {int(lmin)} lux chu kỳ {a_iv}s",
            f"Bật chế độ alert ngưỡng {int(tmax)} độ chu kỳ {a_iv} giây",
            f"Nếu nóng quá {int(tmax)} độ hoặc tối dưới {int(lmin)} lux thì cảnh báo mỗi {a_iv}s",
        ])
        samples.append({
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": alert_q},
                {
                    "role": "assistant",
                    "tool_calls": [{
                        "type": "function",
                        "function": {"name": "set_monitoring_mode", "arguments": json.dumps(alert_args, ensure_ascii=False)},
                    }],
                },
                {"role": "tool", "content": json.dumps({"status": "success", "config": alert_args}, ensure_ascii=False)},
                {"role": "assistant", "content": f"Đã bật chế độ cảnh báo ngưỡng {int(tmax)}°C, chu kỳ {a_iv} giây ạ."},
            ]
        })

        eco_iv = rng.choice([15, 20, 30, 45, 60, 120, 300])
        eco_args = {"mode": "eco", "interval_s": eco_iv, "temp_max": 35.0, "hum_max": 80.0, "lux_min": 50.0}
        eco_q = rng.choice([
            f"Chuyển sang chế độ tiết kiệm eco {eco_iv} giây",
            f"Đo cảm biến chậm lại {eco_iv} giây một lần đi",
            f"Bật chế độ tiết kiệm gửi mỗi {eco_iv} giây",
            f"Đổi sang chế độ ây cô chu kỳ {eco_iv}s",
            "Chuyển sang chế độ tiết kiệm pin",
        ])
        samples.append({
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": eco_q},
                {
                    "role": "assistant",
                    "tool_calls": [{
                        "type": "function",
                        "function": {"name": "set_monitoring_mode", "arguments": json.dumps(eco_args, ensure_ascii=False)},
                    }],
                },
                {"role": "tool", "content": json.dumps({"status": "success", "config": eco_args}, ensure_ascii=False)},
                {"role": "assistant", "content": f"Đã chuyển sang chế độ tiết kiệm eco mỗi {eco_iv} giây ạ."},
            ]
        })

        fast_iv = rng.choice([1, 2, 3])
        fast_args = {"mode": "continuous", "interval_s": fast_iv, "temp_max": 35.0, "hum_max": 80.0, "lux_min": 50.0}
        fast_q = rng.choice([
            f"Bật giám sát liên tục nhanh mỗi {fast_iv} giây",
            f"Đo cảm biến liên tục {fast_iv} giây một lần",
            f"Chuyển sang chế độ đo nhanh continuous {fast_iv}s",
            f"Gửi dữ liệu nhanh lên {fast_iv} giây một lần nhé",
            "Chuyển sang chế độ theo dõi nhanh",
        ])
        samples.append({
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": fast_q},
                {
                    "role": "assistant",
                    "tool_calls": [{
                        "type": "function",
                        "function": {"name": "set_monitoring_mode", "arguments": json.dumps(fast_args, ensure_ascii=False)},
                    }],
                },
                {"role": "tool", "content": json.dumps({"status": "success", "config": fast_args}, ensure_ascii=False)},
                {"role": "assistant", "content": f"Đã bật giám sát liên tục mỗi {fast_iv} giây ạ."},
            ]
        })

        norm_iv = rng.choice([5, 10])
        norm_args = {"mode": "normal", "interval_s": norm_iv, "temp_max": 35.0, "hum_max": 80.0, "lux_min": 50.0}
        norm_q = rng.choice([
            "Đặt lại chế độ giám sát bình thường",
            "Chuyển về chế độ normal mặc định",
            f"Khôi phục chế độ đo bình thường {norm_iv} giây",
            f"Đưa Board 2 về chế độ chuẩn {norm_iv}s",
        ])
        samples.append({
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": norm_q},
                {
                    "role": "assistant",
                    "tool_calls": [{
                        "type": "function",
                        "function": {"name": "set_monitoring_mode", "arguments": json.dumps(norm_args, ensure_ascii=False)},
                    }],
                },
                {"role": "tool", "content": json.dumps({"status": "success", "config": norm_args}, ensure_ascii=False)},
                {"role": "assistant", "content": f"Đã đưa Nút 2 về chế độ bình thường {norm_iv} giây ạ."},
            ]
        })

    # ==========================================================
    # 4. TỪ CHỐI THIẾT BỊ KHÔNG TỒN TẠI (~10%) & HỎI ĐÁP ĐỜI SỐNG (~18%)
    # ==========================================================
    refusal_templates = [
        ("Bật đèn LED", "Nút cảm biến hiện chỉ có DHT22 và BH1750, chưa gắn đèn LED ạ."),
        ("Tắt đèn LED", "Board 2 chưa nối đèn LED nên không thể bật tắt bạn nhé."),
        ("Mở đèn phòng", "Hệ thống chỉ có cảm biến DHT22 và BH1750, không có công tắc đèn ạ."),
        ("Bật đèn ngủ", "Nút 2 hiện chỉ đọc môi trường, chưa gắn đèn ngoài ạ."),
        ("Bật quạt", "Board 2 hiện chỉ gắn DHT22 và BH1750, chưa có relay điều khiển quạt."),
        ("Tắt quạt đi nóng quá", "Mạch chưa nối relay hay quạt, bạn muốn xem nhiệt độ hiện tại không?"),
        ("Đóng relay số 1", "Nút cảm biến chưa gắn module relay ngoài bạn nhé."),
        ("Kích hoạt máy bơm nước", "Hệ thống hiện chỉ giám sát cảm biến, chưa gắn relay máy bơm ạ."),
        ("Bật còi báo động", "Board 2 chưa gắn còi hú hay thiết bị chấp hành ngoài ạ."),
        ("Mở điều hòa 24 độ", "Hệ thống chỉ đọc DHT22/BH1750, chưa điều khiển điều hòa ạ."),
        ("Đóng rèm cửa lại", "Nút 2 chưa gắn động cơ hay công tắc rèm cửa bạn nhé."),
        ("Tắt tivi", "Trợ lý chỉ giám sát nhiệt độ, độ ẩm, ánh sáng trên Board 2 ạ."),
    ]
    everyday_qa_pairs = [
        ("Trời nóng 35 độ nên làm gì cho đỡ mệt?", "Bạn nên uống đủ nước, mặc đồ thoáng mát, nghỉ ngơi chỗ râm và tránh ra nắng gắt giữa trưa nhé."),
        ("Trời nắng gắt đi ngoài đường cần chú ý gì?", "Bạn nhớ đội mũ, đeo kính râm, mặc áo chống nắng và bổ sung nước điện giải thường xuyên."),
        ("Làm sao để ngủ ngon hơn vào ban đêm?", "Bạn nên tắt bớt ánh sáng xanh trước khi ngủ 30 phút, giữ phòng mát yên tĩnh và ngủ đúng giờ."),
        ("Ngồi học bài hay đọc sách nhiều bị mỏi mắt thì làm sao?", "Bạn áp dụng quy tắc 20-20-20: mỗi 20 phút nhìn xa 6 mét trong 20 giây và giữ ánh sáng đủ dịu."),
        ("Mùa nồm độ ẩm cao xử lý sao cho nhà đỡ nhớp nháp?", "Bạn nên đóng kín cửa sổ hướng gió ẩm, lau nhà bằng khăn khô và bật điều hòa chế độ khô (Dry) hoặc máy hút ẩm."),
        ("Một ngày người lớn nên uống bao nhiêu nước?", "Trung bình khoảng 1,5 đến 2 lít nước mỗi ngày, tùy cân nặng và mức độ vận động."),
        ("Ánh sáng tiêu chuẩn để đọc sách là khoảng bao nhiêu lux?", "Ánh sáng phù hợp cho đọc sách và học tập thường từ 300 đến 500 lux để bảo vệ mắt."),
        ("Nhiệt độ phòng lý tưởng để ngủ ngon là bao nhiêu?", "Khoảng 24 đến 26°C cùng độ ẩm 50–65% giúp cơ thể dễ chìm vào giấc ngủ sâu hơn."),
        ("Uống cà phê buổi tối có ảnh hưởng giấc ngủ không?", "Có ạ, caffeine giữ tỉnh táo khoảng 4–6 tiếng nên tốt nhất bạn hạn chế uống sau 3 giờ chiều."),
        ("Làm thế nào để tập trung học bài hiệu quả?", "Bạn có thể chia phiên học 25 phút tập trung rồi nghỉ 5 phút (Pomodoro) và tắt thông báo điện thoại."),
        ("Thủ đô của Việt Nam là gì?", "Thủ đô của Việt Nam là Hà Nội ạ."),
        ("Thành phố nào đông dân nhất Việt Nam?", "Thành phố Hồ Chí Minh là thành phố đông dân và sầm uất nhất Việt Nam."),
        ("Nước sôi ở nhiệt độ bao nhiêu độ C?", "Ở áp suất khí quyển bình thường, nước tinh khiết sôi ở 100°C."),
        ("Trái Đất quay quanh Mặt Trời hết bao lâu?", "Trái Đất mất khoảng 365 ngày (1 năm) để quay hết một vòng quanh Mặt Trời."),
        ("1 giờ có bao nhiêu giây?", "1 giờ có 60 phút, tương đương 3.600 giây ạ."),
        ("15 nhân 12 bằng bao nhiêu?", "15 nhân 12 bằng 180 ạ."),
        ("Vitamin C có nhiều trong những loại quả nào?", "Vitamin C có nhiều trong cam, chanh, bưởi, ổi, kiwi và dâu tây."),
        ("Khí nào chiếm tỷ lệ lớn nhất trong không khí?", "Khí Nitơ (N2) chiếm khoảng 78% thể tích không khí, còn Oxy chiếm khoảng 21%."),
        ("MQTT là gì?", "MQTT là giao thức nhắn tin publish/subscribe siêu nhẹ, tiết kiệm băng thông, rất phổ biến cho thiết bị IoT như ESP32."),
        ("ESP32 là gì?", "ESP32 là dòng vi điều khiển giá rẻ của Espressif tích hợp sẵn Wi-Fi, Bluetooth và nhiều chân giao tiếp ngoại vi."),
        ("ESP32-S3 khác gì ESP32 thường?", "ESP32-S3 có nhân LX7 mạnh hơn, hỗ trợ tăng tốc vector AI/âm thanh và nhiều chân GPIO, phù hợp làm trợ lý giọng nói."),
        ("Cảm biến DHT22 đo được gì?", "DHT22 là cảm biến số đo đồng thời nhiệt độ (-40 đến 80°C) và độ ẩm không khí (0–100%)."),
        ("Cảm biến BH1750 dùng giao tiếp gì?", "BH1750 là cảm biến đo cường độ ánh sáng (đơn vị lux) sử dụng chuẩn giao tiếp nối tiếp I2C."),
        ("LLM là viết tắt của từ gì?", "LLM viết tắt của Large Language Model — mô hình ngôn ngữ lớn có khả năng hiểu và sinh văn bản tự nhiên."),
        ("MCP trong hệ thống AI là gì?", "MCP (Model Context Protocol) là giao thức chuẩn giúp mô hình AI gọi hàm, đọc cảm biến và tương tác với hệ thống bên ngoài."),
        ("QLoRA là kỹ thuật gì?", "QLoRA kết hợp lượng tử hóa 4-bit và LoRA để tinh chỉnh mô hình AI lớn trên GPU bộ nhớ vừa phải."),
        ("I2S dùng để làm gì trên vi điều khiển?", "I2S là giao tiếp số chuyên truyền dữ liệu âm thanh chất lượng cao giữa vi điều khiển với micro hoặc mạch khuếch đại loa."),
        ("WebSocket khác gì HTTP thông thường?", "WebSocket giữ kết nối hai chiều liên tục giúp truyền âm thanh và dữ liệu thời gian thực ít độ trễ hơn HTTP."),
        ("FastAPI là gì?", "FastAPI là framework Python hiệu năng cao dùng để xây dựng REST API và WebSocket server rất nhanh."),
        ("Python là ngôn ngữ gì?", "Python là ngôn ngữ lập trình bậc cao dễ đọc, phổ biến hàng đầu trong AI, xử lý dữ liệu và backend."),
        ("Xin chào bạn là ai?", "Chào bạn! Tôi là Trợ lý AIoT HUTECH, có thể đọc cảm biến phòng, kiểm tra ESP32 và trò chuyện cùng bạn."),
        ("Xin chào trợ lý AIoT", "Chào bạn! Cần xem nhiệt độ, độ ẩm, ánh sáng hay hỏi gì cứ nói với tôi nhé."),
        ("Alo nghe rõ không", "Nghe rõ ạ! Bạn cần kiểm tra phòng hay hỏi thông tin gì không?"),
        ("Bạn làm được những gì?", "Tôi đọc cảm biến DHT22/BH1750, đổi chế độ Nút 2 và trả lời câu hỏi thường ngày cho bạn ạ."),
        ("Cảm ơn bạn nhiều nhé", "Không có chi! Cần hỗ trợ gì bạn cứ gọi tôi bất cứ lúc nào nhé."),
        ("Tạm biệt nhé", "Tạm biệt bạn! Chúc bạn một ngày làm việc thật hiệu quả."),
        ("Trường HUTECH ở đâu?", "Trường Đại học Công nghệ TP.HCM (HUTECH) tọa lạc tại TP. Hồ Chí Minh ạ."),
        ("Hôm nay tôi hơi mệt, cho xin lời khuyên chút đi", "Bạn nên nghỉ ngơi ngắn, hít thở sâu, uống một cốc nước ấm và tránh ngồi nhìn màn hình liên tục nhé."),
        ("Kể giúp tôi một câu động viên ngắn để học bài đi", "Mỗi bước tiến nhỏ hôm nay đều tạo nên kết quả lớn ngày mai, cố lên bạn nhé!"),
        ("Làm sao bảo quản đồ điện tử khi trời ẩm?", "Bạn nên đặt thiết bị nơi khô ráo thoáng khí, có thể dùng gói hút ẩm silicagel trong hộp kín."),
        ("Ánh sáng vàng và ánh sáng trắng khác gì nhau khi học?", "Ánh sáng trắng (5000–6500K) giúp tỉnh táo tập trung, còn ánh sáng vàng ấm dịu mắt hơn khi đọc buổi tối."),
        ("Đoán xem vì sao Wi-Fi trong phòng hay chập chờn?", "Thường do tường bê tông cản sóng, router đặt xa hoặc trùng kênh Wi-Fi 2.4 GHz với các thiết bị lân cận."),
        ("Chuẩn giao tiếp I2C cần mấy dây tín hiệu?", "I2C chỉ cần 2 dây tín hiệu chính là SDA (dữ liệu) và SCL (xung nhịp) cùng dây nguồn GND/VCC."),
        ("À...", "Bạn cần hỏi về cảm biến phòng hay thông tin gì cứ nói rõ giúp mình nhé."),
    ]

    while len(samples) < total:
        if rng.random() < 0.36:
            base_u, base_a = rng.choice(refusal_templates)
            u = f"{rng.choice(polite_prefixes)}{base_u}{rng.choice(polite_suffixes)}".strip()
            a = base_a
        else:
            base_u, a = rng.choice(everyday_qa_pairs)
            if rng.random() < 0.35 and not base_u.startswith(("Xin chào", "Alo", "Cảm ơn", "Tạm biệt", "À")):
                u = f"{rng.choice(['', 'Bạn ơi ', 'Cho mình hỏi '])}{base_u}".strip()
            else:
                u = base_u
        samples.append({
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": u},
                {"role": "assistant", "content": a},
            ]
        })

    samples = samples[:total]
    rng.shuffle(samples)
    return samples


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--total", type=int, default=4000, help="Tổng số mẫu sinh ra (mặc định 4000).")
    parser.add_argument(
        "--outfile",
        type=str,
        default=os.path.join(BASE_DIR, "data", "dataset_iot_overnight.jsonl"),
        help="Đường dẫn file JSONL đầu ra.",
    )
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    out_path = os.path.abspath(args.outfile)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    samples = build_samples(args.total, seed=args.seed)

    with open(out_path, "w", encoding="utf-8") as f:
        for entry in samples:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    print(f"✅ ĐÃ SINH THÀNH CÔNG {len(samples)} MẪU DATASET (ĐỒNG BỘ SYSTEM_PROMPT) VÀO '{out_path}'!")


if __name__ == "__main__":
    main()
