# -*- coding: utf-8 -*-
"""
Gộp LoRA Adapter (qwen_aiot_lora_final) vào base model Qwen/Qwen2.5-3B-Instruct trên CPU,
chuyển sang GGUF (Q8_0) bằng llama.cpp converter và tự động nạp vào Ollama (mặc định: qwen-aiot:3b).
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
BRAIN_DIR = os.path.join(ROOT_DIR, "1_Brain_MCP")
if BRAIN_DIR not in sys.path:
    sys.path.insert(0, BRAIN_DIR)

try:
    from mcp_server import SYSTEM_PROMPT
except Exception:
    SYSTEM_PROMPT = (
        "Bạn là Trợ lý AIoT HUTECH kết nối với Nút 2 (ESP32-DevKitC-1 gắn DHT22 và BH1750, chưa gắn LED/Relay). "
        "Hãy gọi đúng MCP Tool ('read_sensor_data', 'query_node_status', 'set_monitoring_mode') và trả lời ngắn gọn tiếng Việt (<25 từ)."
    )

CONVERTER_PY = r"E:\AI\tools\llama_cpp_conv\convert_hf_to_gguf.py"
QWEN25_TOOL_TEMPLATE = r"""{{- if .Messages }}
{{- if or .System .Tools }}<|im_start|>system
{{- if .System }}
{{ .System }}
{{- end }}
{{- if .Tools }}

# Tools

You may call one or more functions to assist with the user query.

You are provided with function signatures within <tools></tools> XML tags:
<tools>
{{- range .Tools }}
{"type": "function", "function": {"name": "{{ .Function.Name }}", "description": "{{ .Function.Description }}"{{- if .Function.Parameters }}, "parameters": {"type": "{{ .Function.Parameters.Type }}", "properties": { {{- $pi := 0 }}{{- range $k, $v := .Function.Parameters.Properties }}{{- if $pi }}, {{ end }}"{{ $k }}": {"type": "{{ $v.Type }}"{{- if $v.Enum }}, "enum": [{{- range $ei, $ev := $v.Enum }}{{- if $ei }}, {{ end }}"{{ $ev }}"{{- end }}]{{- end }}{{- if $v.Description }}, "description": "{{ $v.Description }}"{{- end }}}{{- $pi = 1 }}{{- end }}}, "required": [{{- range $ri, $rv := .Function.Parameters.Required }}{{- if $ri }}, {{ end }}"{{ $rv }}"{{- end }}]}{{- end }}}}
{{- end }}
</tools>

For each function call, return a json object with function name and arguments within <tool_call></tool_call> XML tags:
<tool_call>
{"name": <function-name>, "arguments": <args-json-object>}
</tool_call>
{{- end }}<|im_end|>
{{ end }}
{{- range $i, $_ := .Messages }}
{{- $last := eq (len (slice $.Messages $i)) 1 -}}
{{- if eq .Role "user" }}<|im_start|>user
{{ .Content }}<|im_end|>
{{ else if eq .Role "assistant" }}<|im_start|>assistant
{{ if .Content }}{{ .Content }}
{{- else if .ToolCalls }}<tool_call>
{{ range .ToolCalls }}{"name": "{{ .Function.Name }}", "arguments": {{ .Function.Arguments }}}
{{ end }}</tool_call>
{{- end }}{{ if not $last }}<|im_end|>
{{ end }}
{{- else if eq .Role "tool" }}<|im_start|>user
<tool_response>
{{ .Content }}
</tool_response><|im_end|>
{{ end }}
{{- if and (ne .Role "assistant") $last }}<|im_start|>assistant
{{ end }}
{{- end }}
{{- else }}
{{- if .System }}<|im_start|>system
{{ .System }}<|im_end|>
{{ end }}{{ if .Prompt }}<|im_start|>user
{{ .Prompt }}<|im_end|>
{{ end }}<|im_start|>assistant
{{ end }}{{ .Response }}{{ if .Response }}<|im_end|>{{ end }}"""


def main():
    parser = argparse.ArgumentParser(description="Merge QLoRA adapter -> GGUF -> Ollama model")
    parser.add_argument("--base-id", default="Qwen/Qwen2.5-3B-Instruct")
    parser.add_argument("--lora-dir", default=os.path.join(BASE_DIR, "qwen_aiot_lora_final"))
    parser.add_argument("--merged-dir", default=os.path.join(BASE_DIR, "merged_qwen_aiot_3b"))
    parser.add_argument("--gguf-path", default=os.path.join(BASE_DIR, "qwen_aiot_3b-q8_0.gguf"))
    parser.add_argument("--outtype", default="q8_0", choices=["f16", "bf16", "q8_0"])
    parser.add_argument("--model-name", default="qwen-aiot:3b")
    parser.add_argument(
        "--modelfile",
        default=os.path.join(ROOT_DIR, "7_Infra_Server", "ollama", "Modelfile.aiot3b"),
    )
    parser.add_argument("--reuse-gguf", action="store_true", help="Dùng luôn file GGUF hiện có, chỉ tạo lại Modelfile và ollama create.")
    parser.add_argument("--cleanup-temp", action="store_true", help="Xóa thư mục merged & file GGUF tạm sau khi tạo Ollama.")
    args = parser.parse_args()

    os.environ.setdefault("HF_HOME", r"E:\AI\Models\HuggingFace")
    os.environ.setdefault("HF_HUB_CACHE", r"E:\AI\Models\HuggingFace\hub")

    t0 = time.time()
    if args.reuse_gguf and os.path.exists(args.gguf_path):
        print(f"[1-2/4] Tái sử dụng GGUF có sẵn: {args.gguf_path}")
    else:
        if not os.path.isdir(args.lora_dir):
            raise FileNotFoundError(f"Không thấy adapter LoRA tại: {args.lora_dir}")
        if not os.path.exists(CONVERTER_PY):
            raise FileNotFoundError(f"Không thấy convert_hf_to_gguf.py tại: {CONVERTER_PY}")

        print(f"[1/4] Nạp base model '{args.base_id}' trên CPU (bf16) & gộp LoRA '{args.lora_dir}'...")
        tokenizer = AutoTokenizer.from_pretrained(args.lora_dir, local_files_only=True)
        base = AutoModelForCausalLM.from_pretrained(
            args.base_id,
            dtype=torch.bfloat16,
            device_map="cpu",
            local_files_only=True,
        )
        merged = PeftModel.from_pretrained(base, args.lora_dir, device_map="cpu").merge_and_unload()
        os.makedirs(args.merged_dir, exist_ok=True)
        merged.save_pretrained(args.merged_dir, safe_serialization=True)
        tokenizer.save_pretrained(args.merged_dir)
        del merged, base
        print(f"    OK merged -> {args.merged_dir} ({time.time() - t0:.1f}s)")

        print(f"[2/4] Chuyển HF -> GGUF ({args.outtype}) tại {args.gguf_path}...")
        subprocess.run(
            [sys.executable, "-u", CONVERTER_PY, args.merged_dir, "--outfile", args.gguf_path, "--outtype", args.outtype],
            check=True,
        )

    print(f"[3/4] Ghi Modelfile tại {args.modelfile}...")
    os.makedirs(os.path.dirname(args.modelfile), exist_ok=True)
    safe_sys = SYSTEM_PROMPT.replace('"', '\\"')
    modelfile_txt = (
        f"FROM {args.gguf_path}\n"
        f'TEMPLATE """{QWEN25_TOOL_TEMPLATE}"""\n'
        "PARAMETER num_ctx 8192\n"
        "PARAMETER temperature 0.1\n"
        "PARAMETER top_p 0.9\n"
        "PARAMETER repeat_penalty 1.0\n"
        "PARAMETER num_predict 160\n"
        "PARAMETER num_gpu 99\n"
        f'SYSTEM "{safe_sys}"\n'
    )
    with open(args.modelfile, "w", encoding="utf-8") as f:
        f.write(modelfile_txt)

    print(f"[4/4] Tạo model Ollama '{args.model_name}'...")
    subprocess.run(["ollama", "create", args.model_name, "-f", args.modelfile], check=True)

    if args.cleanup_temp:
        shutil.rmtree(args.merged_dir, ignore_errors=True)
        if os.path.exists(args.gguf_path):
            os.remove(args.gguf_path)
        print("🧹 Đã dọn thư mục merged & GGUF tạm.")

    print(f"\n✅ HOÀN TẤT NẠP MODEL '{args.model_name}' VÀO OLLAMA TRONG {time.time() - t0:.1f}s!")
    print(f"👉 Dùng thử cho AIoT: $env:IOT_OLLAMA_MODEL='{args.model_name}'")


if __name__ == "__main__":
    main()
