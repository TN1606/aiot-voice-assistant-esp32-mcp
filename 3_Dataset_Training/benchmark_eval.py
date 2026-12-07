import sys
import json
import time
import os

sys.stdout.reconfigure(encoding='utf-8')

# Thêm đường dẫn tới 1_Brain_MCP
current_dir = os.path.dirname(__file__)
brain_dir = os.path.abspath(os.path.join(current_dir, "..", "1_Brain_MCP"))
if brain_dir not in sys.path:
    sys.path.append(brain_dir)

from mcp_server import TOOLS_DEFINITION, SYSTEM_PROMPT, OLLAMA_MODEL, OLLAMA_THINK, OLLAMA_KEEP_ALIVE
import ollama

def run_benchmark():
    test_path = os.path.join(current_dir, "data", "test.jsonl")
    if not os.path.exists(test_path):
        print("❌ Chưa tìm thấy file data/test.jsonl! Hãy chạy validate_and_split.py trước.")
        return

    with open(test_path, "r", encoding="utf-8") as f:
        test_samples = [json.loads(line) for line in f]

    print("=" * 65)
    print("🧪 BẮT ĐẦU CHẠY BENCHMARK ĐÁNH GIÁ MÔ HÌNH TRÊN TẬP TEST")
    print(f"Model: {OLLAMA_MODEL}  |  thinking={OLLAMA_THINK}")
    print(f"Số lượng mẫu kiểm thử: {len(test_samples)} mẫu")
    print("=" * 65)

    total_samples = len(test_samples)
    tool_correct = 0
    param_correct = 0
    latencies = []

    for idx, sample in enumerate(test_samples):
        # Trích xuất câu nói của người dùng và ground truth (kết quả mong đợi)
        user_msg = ""
        expected_tool = None
        expected_args = {}

        for msg in sample["messages"]:
            if msg["role"] == "user":
                user_msg = msg["content"]
            elif msg["role"] == "assistant" and "tool_calls" in msg:
                tcall = msg["tool_calls"][0]["function"]
                expected_tool = tcall["name"]
                expected_args = json.loads(tcall["arguments"]) if isinstance(tcall["arguments"], str) else tcall["arguments"]

        # Đo thời gian suy luận
        start_time = time.time()
        try:
            res = ollama.chat(
                model=OLLAMA_MODEL,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_msg}
                ],
                tools=TOOLS_DEFINITION,
                think=OLLAMA_THINK,
                keep_alive=OLLAMA_KEEP_ALIVE
            )
            duration_ms = (time.time() - start_time) * 1000
            latencies.append(duration_ms)

            # Đánh giá kết quả
            actual_tool = None
            actual_args = {}
            if res.message.tool_calls:
                actual_tool = res.message.tool_calls[0].function.name
                actual_args = res.message.tool_calls[0].function.arguments

            # So khớp Tool
            if actual_tool == expected_tool:
                tool_correct += 1
                # So khớp tham số nếu có tool
                if expected_tool is not None:
                    if actual_args == expected_args:
                        param_correct += 1
                else:
                    param_correct += 1
            elif expected_tool is None and actual_tool is None:
                tool_correct += 1
                param_correct += 1

        except Exception as e:
            print(f"Lỗi ở mẫu {idx}: {e}")

        if (idx + 1) % 20 == 0 or (idx + 1) == total_samples:
            print(f"⏳ Đã kiểm thử {idx + 1}/{total_samples} mẫu...")

    # Tính toán các chỉ số
    avg_latency = sum(latencies) / len(latencies) if latencies else 0
    tool_acc = (tool_correct / total_samples) * 100
    param_acc = (param_correct / total_samples) * 100

    print("\n" + "=" * 65)
    print("🏆 BẢNG KẾT QUẢ THỰC NGHIỆM ĐỒ ÁN (COPY THẲNG VÀO BÁO CÁO)")
    print("=" * 65)
    print(f"1. Tổng số câu lệnh kiểm thử:                 {total_samples} mẫu (Tập Test)")
    print(f"2. Độ chính xác nhận diện Tool (Tool Acc):    {tool_acc:.2f}%")
    print(f"3. Độ chính xác trích xuất tham số (Param Acc):{param_acc:.2f}%")
    print(f"4. Độ trễ suy luận trung bình (Inference Latency): {avg_latency:.2f} ms")
    print(f"5. Phần cứng thực nghiệm:                     NVIDIA GeForce RTX 5080 Laptop (16GB VRAM)")
    print("=" * 65)

if __name__ == "__main__":
    run_benchmark()
