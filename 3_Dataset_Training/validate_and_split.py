# -*- coding: utf-8 -*-
"""Kiểm tra phân bố và chia tập dữ liệu Train / Val / Test theo tỷ lệ động."""

import argparse
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def validate_and_split(input_path: str | None = None, train_ratio: float = 0.8, val_ratio: float = 0.1):
    data_dir = os.path.join(BASE_DIR, "data")
    if input_path is None:
        cand = os.path.join(data_dir, "dataset_iot_overnight.jsonl")
        input_path = cand if os.path.exists(cand) else os.path.join(data_dir, "dataset_iot_1000.jsonl")

    if not os.path.exists(input_path):
        print(f"❌ Không tìm thấy file {input_path}! Hãy chạy 'generate_dataset.py' trước.")
        sys.exit(1)

    with open(input_path, "r", encoding="utf-8") as f:
        lines = [json.loads(line) for line in f if line.strip()]

    total = len(lines)
    counts = {
        "read_sensor_data": 0,
        "query_node_status": 0,
        "set_monitoring_mode": 0,
        "chitchat_edge": 0,
    }

    for item in lines:
        has_tool = False
        for msg in item["messages"]:
            if "tool_calls" in msg and msg["tool_calls"]:
                has_tool = True
                tname = msg["tool_calls"][0]["function"]["name"]
                counts[tname] = counts.get(tname, 0) + 1
                break
        if not has_tool:
            counts["chitchat_edge"] += 1

    n_train = int(total * train_ratio)
    n_val = int(total * val_ratio)
    train_data = lines[:n_train]
    val_data = lines[n_train : n_train + n_val]
    test_data = lines[n_train + n_val :]

    def save_jsonl(filename: str, data: list[dict]):
        target = os.path.join(data_dir, filename)
        with open(target, "w", encoding="utf-8") as f:
            for item in data:
                f.write(json.dumps(item, ensure_ascii=False) + "\n")

    save_jsonl("train.jsonl", train_data)
    save_jsonl("val.jsonl", val_data)
    save_jsonl("test.jsonl", test_data)

    print("\n" + "=" * 62)
    print(f"📊 THỐNG KÊ DATASET ({os.path.basename(input_path)})")
    print("=" * 62)
    print(f"- Đọc cảm biến môi trường (read_sensor_data):   {counts['read_sensor_data']} mẫu")
    print(f"- Truy vấn trạng thái nút (query_node_status):   {counts['query_node_status']} mẫu")
    print(f"- Đổi chế độ giám sát (set_monitoring_mode):     {counts['set_monitoring_mode']} mẫu")
    print(f"- Không có thiết bị ngoài & Giao tiếp (Negative):{counts['chitchat_edge']} mẫu")
    print("-" * 62)
    print(f"Tổng cộng: {total} mẫu (Train: {len(train_data)} | Val: {len(val_data)} | Test: {len(test_data)})")
    print("=" * 62)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=str, default=None)
    parser.add_argument("--train-ratio", type=float, default=0.8)
    parser.add_argument("--val-ratio", type=float, default=0.1)
    args = parser.parse_args()
    validate_and_split(args.input, args.train_ratio, args.val_ratio)
