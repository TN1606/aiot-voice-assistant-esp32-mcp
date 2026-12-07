import sys
import os
import time

sys.stdout.reconfigure(encoding='utf-8')

# Thêm đường dẫn tới 1_Brain_MCP để import mcp_server
current_dir = os.path.dirname(__file__)
brain_dir = os.path.abspath(os.path.join(current_dir, "..", "1_Brain_MCP"))
if brain_dir not in sys.path:
    sys.path.append(brain_dir)

from mcp_server import process_user_command, device_states, current_sensor_data
from tts_engine import TTSEngine
from stt_engine import STTEngine

def main():
    print("=" * 65)
    print("🎙️ TRỢ LÝ GIỌNG NÓI AIoT HUTECH - ĐẦY ĐỦ VÒNG LẶP ÂM THANH")
    print("   ESP32-S3 AI Brain | MCP Server | Qwen 3.5 9B | STT & TTS")
    print("=" * 65)
    print("Chế độ hoạt động:")
    print("  [1] Nhấn phím '1' để NÓI QUA MICROPHONE (Full Voice Loop)")
    print("  [2] Nhấn phím '2' để GÕ PHÍM (AI vẫn đọc câu trả lời ra loa)")
    print("  [exit] Thoát chương trình")
    print("-" * 65)

    tts = TTSEngine()
    stt = STTEngine()

    welcome_msg = "Trợ lý AIoT HUTECH đã sẵn sàng! Bạn cần điều khiển thiết bị gì ạ?"
    print(f"🤖 [Trợ lý]: {welcome_msg}")
    tts.speak(welcome_msg)

    while True:
        try:
            mode = input("\n👉 Chọn chế độ [1: Nói qua mic | 2: Gõ phím | exit]: ").strip().lower()
            if mode in ["exit", "quit", "thoat"]:
                farewell = "Tạm biệt bạn, chúc một ngày tốt lành!"
                print(f"🤖 [Trợ lý]: {farewell}")
                tts.speak(farewell)
                break

            user_cmd = ""
            if mode == "1":
                user_cmd = stt.listen_from_mic()
                if not user_cmd:
                    continue
                print(f"👤 [Bạn đã nói]: \"{user_cmd}\"")
            elif mode == "2":
                user_cmd = input("👤 Nhập câu lệnh của bạn: ").strip()
                if not user_cmd:
                    continue
            else:
                print("⚠️ Vui lòng chọn 1 hoặc 2!")
                continue

            start_time = time.time()
            ai_reply = process_user_command(user_cmd)
            duration_ms = int((time.time() - start_time) * 1000)

            print(f"⏱️ [Độ trễ suy luận AI]: {duration_ms} ms")
            print(f"🤖 [Trợ lý]: {ai_reply}")

            tts.speak(ai_reply)

        except (KeyboardInterrupt, EOFError):
            print("\nĐã dừng trợ lý giọng nói.")
            break

if __name__ == "__main__":
    main()
