# Kết quả benchmark Qwen3.5:9B — 24/11/2026

## Cấu hình thực nghiệm

| Mục | Giá trị |
|---|---|
| Model | `qwen3.5:9b` (Q4_K_M, 6.6 GB) |
| Runtime | Ollama 0.40.17, `think=False` |
| GPU | NVIDIA GeForce RTX 5080 Laptop 16GB |
| CPU / RAM | Intel Core Ultra 9 275HX / 64 GB |
| Tập test | `3_Dataset_Training/data/test.jsonl` — 100 mẫu |
| Prompt | `SYSTEM_PROMPT` trong `mcp_server.py` |
| Tools | `read_sensor_data`, `control_device`, `query_device_status` |

## Kết quả

| Chỉ số | Kết quả |
|---|---:|
| Tổng số câu lệnh | 100 |
| Độ chính xác nhận diện Tool (Tool Acc) | **91,00%** |
| Độ chính xác trích xuất tham số (Param Acc) | **86,00%** |
| Độ trễ suy luận trung bình | **714,59 ms** |

## So sánh với cấu hình cũ

| Model / máy | Tool Acc | Latency |
|---|---:|---:|
| `qwen2.5:3b` / RTX 5070 8GB (số cũ trong báo cáo) | 89,00% | 293,89 ms |
| `qwen3.5:9b` / RTX 5080 16GB (số mới) | **91,00%** | 714,59 ms |

Model mới tăng độ chính xác Tool +2 điểm phần trăm, đổi lại latency tăng ~0,42 s. Với trợ lý giọng nói, 714 ms vẫn nằm trong ngưỡng phản hồi tự nhiên; nếu cần nhanh hơn có thể dùng `qwen2.5:3b`.

## Cách tái lập

```powershell
# Ollama phải chạy và model đã tải trên ổ E
ollama list

# Chạy benchmark (mặc định qwen3.5:9b, think=False)
py E:\DoAn_Robot_AI\IOT\3_Dataset_Training\benchmark_eval.py
```

Đổi model qua biến môi trường:

```powershell
$env:IOT_OLLAMA_MODEL = "qwen2.5:3b"
$env:IOT_OLLAMA_THINK = "0"
py E:\DoAn_Robot_AI\IOT\3_Dataset_Training\benchmark_eval.py
```

## Ghi chú

- Số cũ 89,00% / 293,89 ms trong báo cáo trước đây là của `qwen2.5:3b` trên máy 8GB VRAM; không sửa lại báo cáo cũ, chỉ bổ sung kết quả mới.
- `Param Acc` 86% thấp hơn Tool Acc do một số mẫu có tham số `sensor_type=all` hoặc `device=all` mà model chọn giá trị cụ thể; có thể cải thiện bằng fine-tune QLoRA trên dataset hiện có.
- Fine-tune vẫn dùng base `Qwen/Qwen2.5-3B-Instruct` trong `train_qwen.py`; nếu muốn fine-tune 9B cần cấu hình QLoRA và bộ nhớ khác.
