# -*- coding: utf-8 -*-
"""
Đánh giá trực tiếp Base Qwen/Qwen2.5-3B-Instruct và phiên bản Fine-tuned QLoRA
(qwen_aiot_lora_final) trên 100 mẫu tập Test độc lập (data/test.jsonl).

Cách dùng:
  py eval_qlora.py --mode base
  py eval_qlora.py --mode qlora
  py eval_qlora.py --mode both
"""

import argparse
import json
import os
import re
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BRAIN_DIR = os.path.abspath(os.path.join(BASE_DIR, "..", "1_Brain_MCP"))
if BRAIN_DIR not in sys.path:
    sys.path.insert(0, BRAIN_DIR)
from mcp_server import TOOLS_DEFINITION

TOOL_CALL_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)


def extract_tool_call(output_text: str):
    match = TOOL_CALL_RE.search(output_text)
    if not match:
        return None, {}
    try:
        payload = json.loads(match.group(1))
        name = payload.get("name")
        args = payload.get("arguments") or {}
        if isinstance(args, str):
            args = json.loads(args)
        return name, args
    except Exception:
        return None, {}


def _args_match(expected: dict, actual: dict) -> bool:
    if not isinstance(actual, dict):
        return False
    for k, v in expected.items():
        if k not in actual:
            return False
        av = actual[k]
        if isinstance(v, (int, float)) and isinstance(av, (int, float)):
            if abs(float(v) - float(av)) > 1e-4:
                return False
        elif av != v:
            return False
    return True


def eval_model(label: str, adapter_dir: str | None, test_samples: list[dict]) -> dict:
    model_id = "Qwen/Qwen2.5-3B-Instruct"
    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16,
        bnb_4bit_use_double_quant=True,
    )
    tokenizer = AutoTokenizer.from_pretrained(model_id, trust_remote_code=True, local_files_only=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        model_id,
        quantization_config=bnb_config,
        torch_dtype=torch.bfloat16,
        device_map="auto",
        trust_remote_code=True,
        local_files_only=True,
    )
    if adapter_dir:
        model = PeftModel.from_pretrained(model, adapter_dir)
    model.eval()

    total = len(test_samples)
    tool_ok = 0
    param_ok = 0
    neg_total = 0
    neg_ok = 0
    latencies = []

    print(f"\n=== ĐÁNH GIÁ {label} TRÊN {total} MẪU TEST ===")
    with torch.no_grad():
        for idx, sample in enumerate(test_samples):
            sys_msg = ""
            user_msg = ""
            expected_tool = None
            expected_args = {}
            for m in sample["messages"]:
                if m["role"] == "system":
                    sys_msg = m["content"]
                elif m["role"] == "user":
                    user_msg = m["content"]
                elif m["role"] == "assistant" and "tool_calls" in m:
                    fn = m["tool_calls"][0]["function"]
                    expected_tool = fn["name"]
                    raw_args = fn.get("arguments", {})
                    expected_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args

            if expected_tool is None:
                neg_total += 1

            prompt_text = tokenizer.apply_chat_template(
                [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": user_msg},
                ],
                tools=TOOLS_DEFINITION,
                tokenize=False,
                add_generation_prompt=True,
            )
            inputs = tokenizer(prompt_text, return_tensors="pt").to(model.device)
            t0 = time.time()
            out_ids = model.generate(
                **inputs,
                max_new_tokens=96,
                do_sample=False,
                pad_token_id=tokenizer.eos_token_id,
            )
            latencies.append((time.time() - t0) * 1000)

            gen_tokens = out_ids[0][inputs["input_ids"].shape[1]:]
            gen_text = tokenizer.decode(gen_tokens, skip_special_tokens=True)
            actual_tool, actual_args = extract_tool_call(gen_text)

            if actual_tool == expected_tool:
                tool_ok += 1
                if expected_tool is None:
                    param_ok += 1
                    neg_ok += 1
                elif _args_match(expected_args, actual_args):
                    param_ok += 1

            if (idx + 1) % 25 == 0 or (idx + 1) == total:
                print(f"  -> {idx + 1}/{total} mẫu | Tool Acc tạm tính: {tool_ok * 100 / (idx + 1):.1f}%")

    del model
    torch.cuda.empty_cache()

    res = {
        "model": label,
        "samples": total,
        "tool_acc_pct": round(tool_ok * 100 / total, 2),
        "param_acc_pct": round(param_ok * 100 / total, 2),
        "neg_refusal_acc_pct": round(neg_ok * 100 / max(1, neg_total), 2),
        "avg_latency_ms": round(sum(latencies) / len(latencies), 2),
    }
    print(f"📊 {label}: Tool Acc={res['tool_acc_pct']}% | Param Acc={res['param_acc_pct']}% | Refusal Acc={res['neg_refusal_acc_pct']}% | Avg Latency={res['avg_latency_ms']} ms")
    return res


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["base", "qlora", "both"], default="qlora")
    args = parser.parse_args()

    test_path = os.path.join(BASE_DIR, "data", "test.jsonl")
    with open(test_path, "r", encoding="utf-8") as f:
        test_samples = [json.loads(line) for line in f if line.strip()]

    adapter_dir = os.path.join(BASE_DIR, "qwen_aiot_lora_final")
    results = []
    if args.mode in ("base", "both"):
        results.append(eval_model("Base Qwen2.5-3B-Instruct (0-shot)", None, test_samples))
    if args.mode in ("qlora", "both"):
        if not os.path.isdir(adapter_dir):
            raise FileNotFoundError(f"Chưa thấy adapter tại {adapter_dir}")
        results.append(eval_model("Fine-tuned QLoRA Qwen2.5-3B (AIoT)", adapter_dir, test_samples))

    out_path = os.path.join(BASE_DIR, "results_eval_comparison.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\n💾 Đã lưu bảng so sánh vào: {out_path}")


if __name__ == "__main__":
    main()
