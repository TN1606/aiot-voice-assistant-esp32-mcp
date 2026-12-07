import argparse
import inspect
import json
import os
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
import torch
from datasets import Dataset
from peft import LoraConfig
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, TrainingArguments
from trl import SFTTrainer

try:
    from trl import SFTConfig
except ImportError:
    SFTConfig = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BRAIN_DIR = os.path.abspath(os.path.join(BASE_DIR, "..", "1_Brain_MCP"))
if BRAIN_DIR not in sys.path:
    sys.path.insert(0, BRAIN_DIR)
from mcp_server import TOOLS_DEFINITION


def _normalize_messages(msgs):
    """Chuyển arguments dạng JSON string thành dict trước khi gọi Qwen2.5 chat_template."""
    normalized = []
    for msg in msgs:
        m = dict(msg)
        if "tool_calls" in m and m["tool_calls"]:
            fixed_calls = []
            for tc in m["tool_calls"]:
                tc_copy = dict(tc)
                fn = dict(tc_copy.get("function", {}))
                args = fn.get("arguments", {})
                if isinstance(args, str):
                    try:
                        fn["arguments"] = json.loads(args)
                    except json.JSONDecodeError:
                        pass
                tc_copy["function"] = fn
                fixed_calls.append(tc_copy)
            m["tool_calls"] = fixed_calls
        normalized.append(m)
    return normalized


def _load_formatted_dataset(jsonl_path: str, tokenizer) -> Dataset:
    """Đọc JSONL thuần Python để tránh PyArrow tự trộn schema null giữa các tool khác nhau."""
    rows = []
    with open(jsonl_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            msgs = _normalize_messages(item["messages"])
            try:
                text = tokenizer.apply_chat_template(
                    msgs,
                    tools=TOOLS_DEFINITION,
                    tokenize=False,
                    add_generation_prompt=False,
                )
            except TypeError:
                text = tokenizer.apply_chat_template(msgs, tokenize=False, add_generation_prompt=False)
            rows.append({"text": text})
    return Dataset.from_list(rows)


def main():
    parser = argparse.ArgumentParser(description="Huấn luyện QLoRA Qwen2.5 cho AIoT HUTECH")
    parser.add_argument("--model-id", default="Qwen/Qwen2.5-3B-Instruct")
    parser.add_argument("--epochs", type=float, default=3.0)
    parser.add_argument("--max-steps", type=int, default=-1, help="Đặt >0 để giới hạn số bước; -1 để chạy đủ epochs.")
    parser.add_argument("--max-length", type=int, default=1280)
    parser.add_argument("--batch-size", type=int, default=2)
    parser.add_argument("--grad-accum", type=int, default=4)
    parser.add_argument("--lora-r", type=int, default=16)
    parser.add_argument("--lora-alpha", type=int, default=32)
    parser.add_argument("--eval-steps", type=int, default=100)
    parser.add_argument("--save-steps", type=int, default=100)
    parser.add_argument("--output-dir", default=os.path.join(BASE_DIR, "results_qwen_aiot"))
    parser.add_argument("--final-dir", default=os.path.join(BASE_DIR, "qwen_aiot_lora_final"))
    parser.add_argument("--resume", action="store_true", help="Tự động resume từ checkpoint mới nhất.")
    cli_args = parser.parse_args()

    print("=" * 64)
    print(f"🚀 HUẤN LUYỆN QLORA LOCAL CHO {cli_args.model_id} (RTX 5080 16GB)")
    print("=" * 64)

    if not torch.cuda.is_available():
        print("❌ Không tìm thấy GPU CUDA! Hãy kiểm tra driver NVIDIA / PyTorch CUDA.")
        return

    print(f"Thiết bị GPU : {torch.cuda.get_device_name(0)}")
    print(f"VRAM khả dụng: {torch.cuda.get_device_properties(0).total_memory / 1024**3:.2f} GB")

    data_dir = os.path.join(BASE_DIR, "data")
    train_path = os.path.join(data_dir, "train.jsonl")
    val_path = os.path.join(data_dir, "val.jsonl")

    if not os.path.exists(train_path) or not os.path.exists(val_path):
        print("❌ Chưa có data/train.jsonl hoặc data/val.jsonl! Hãy chạy generate_dataset.py + validate_and_split.py.")
        return

    model_id = cli_args.model_id
    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16,
        bnb_4bit_use_double_quant=True,
    )

    print(f"\n>>> Nạp Tokenizer & Base Model từ cache: {model_id}...")
    tokenizer = AutoTokenizer.from_pretrained(model_id, trust_remote_code=True, local_files_only=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        model_id,
        quantization_config=bnb_config,
        dtype=torch.bfloat16,
        attn_implementation="sdpa",
        device_map="auto",
        trust_remote_code=True,
        local_files_only=True,
    )
    model.config.use_cache = False
    model.gradient_checkpointing_enable()

    peft_config = LoraConfig(
        r=cli_args.lora_r,
        lora_alpha=cli_args.lora_alpha,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
    )

    train_dataset = _load_formatted_dataset(train_path, tokenizer)
    val_dataset = _load_formatted_dataset(val_path, tokenizer)
    print(f"Dataset sẵn sàng: Train={len(train_dataset)} | Val={len(val_dataset)}")

    # Kiểm tra nhanh không còn bị double-escape JSON trong <tool_call>
    for sample in train_dataset:
        if "<tool_call>" in sample["text"]:
            snippet = sample["text"].split("<tool_call>")[1].split("</tool_call>")[0].strip()
            print(f"Mẫu chuẩn hóa <tool_call>: {snippet}")
            break

    output_dir = os.path.abspath(cli_args.output_dir)
    log_dir = os.path.join(BASE_DIR, "logs_tensorboard")
    os.environ["TENSORBOARD_LOGGING_DIR"] = log_dir

    common_args = dict(
        output_dir=output_dir,
        eval_strategy="steps",
        eval_steps=cli_args.eval_steps,
        learning_rate=1.5e-4,
        lr_scheduler_type="cosine",
        per_device_train_batch_size=cli_args.batch_size,
        per_device_eval_batch_size=2,
        gradient_accumulation_steps=cli_args.grad_accum,
        num_train_epochs=cli_args.epochs,
        max_steps=cli_args.max_steps,
        weight_decay=0.01,
        warmup_steps=20,
        logging_steps=10,
        bf16=True,
        gradient_checkpointing=True,
        optim="paged_adamw_8bit",
        dataloader_pin_memory=False,
        save_strategy="steps",
        save_steps=cli_args.save_steps,
        save_total_limit=3,
        load_best_model_at_end=True,
        metric_for_best_model="eval_loss",
        greater_is_better=False,
        report_to="tensorboard",
    )

    sft_params = inspect.signature(SFTTrainer.__init__).parameters
    if SFTConfig is not None and "max_seq_length" not in sft_params:
        cfg_params = inspect.signature(SFTConfig.__init__).parameters
        if "logging_dir" in cfg_params:
            common_args["logging_dir"] = log_dir
        if "max_length" in cfg_params:
            common_args["max_length"] = cli_args.max_length
        if "dataset_text_field" in cfg_params:
            common_args["dataset_text_field"] = "text"
        training_args = SFTConfig(**common_args)
        trainer_kwargs = {
            "model": model,
            "train_dataset": train_dataset,
            "eval_dataset": val_dataset,
            "peft_config": peft_config,
            "args": training_args,
        }
        if "processing_class" in sft_params:
            trainer_kwargs["processing_class"] = tokenizer
        elif "tokenizer" in sft_params:
            trainer_kwargs["tokenizer"] = tokenizer
    else:
        if "logging_dir" in inspect.signature(TrainingArguments.__init__).parameters:
            common_args["logging_dir"] = log_dir
        training_args = TrainingArguments(**common_args)
        trainer_kwargs = {
            "model": model,
            "train_dataset": train_dataset,
            "eval_dataset": val_dataset,
            "peft_config": peft_config,
            "dataset_text_field": "text",
            "max_seq_length": cli_args.max_length,
            "tokenizer": tokenizer,
            "args": training_args,
        }

    trainer = SFTTrainer(**trainer_kwargs)
    print(f"\n>>> BẮT ĐẦU HUẤN LUYỆN QLORA 4-BIT (epochs={cli_args.epochs}, max_steps={cli_args.max_steps}, max_length={cli_args.max_length})...")
    t0 = time.time()
    resume_flag = False
    if cli_args.resume and os.path.isdir(output_dir):
        ckpts = [d for d in os.listdir(output_dir) if d.startswith("checkpoint-")]
        resume_flag = len(ckpts) > 0
    train_result = trainer.train(resume_from_checkpoint=resume_flag if resume_flag else None)
    elapsed = time.time() - t0
    eval_metrics = trainer.evaluate()

    final_model_dir = os.path.abspath(cli_args.final_dir)
    trainer.save_model(final_model_dir)
    tokenizer.save_pretrained(final_model_dir)
    peak_gb = torch.cuda.max_memory_allocated() / 1024**3
    print(
        f"\n✅ ĐÃ HUẤN LUYỆN XONG TRONG {elapsed:.1f}s! "
        f"train_loss={train_result.training_loss:.4f} | eval_loss={eval_metrics.get('eval_loss', 0):.4f} | "
        f"peak_vram={peak_gb:.2f} GB"
    )
    print(f"📁 LoRA Adapter lưu tại: {final_model_dir}")
    print(f"👉 Xem đồ thị Loss: tensorboard --logdir={log_dir}")


if __name__ == "__main__":
    main()
