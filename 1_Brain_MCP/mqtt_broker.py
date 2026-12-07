import sys
import asyncio
from amqtt.broker import Broker

sys.stdout.reconfigure(encoding='utf-8')

config = {
    'listeners': {
        'default': {
            'type': 'tcp',
            'bind': '0.0.0.0:1883',
        },
        'ws': {
            'type': 'ws',
            'bind': '0.0.0.0:9001',
        }
    },
    'sys_interval': 10,
    'auth': {
        'allow-anonymous': True,
    }
}

async def start_broker():
    broker = Broker(config)
    await broker.start()
    print("=" * 65)
    print("🚀 MQTT BROKER ĐANG HOẠT ĐỘNG!")
    print("   TCP Port: 1883 (cho ESP32 và MCP Server)")
    print("   WebSocket Port: 9001 (cho Web Dashboard)")
    print("=" * 65)
    while True:
        await asyncio.sleep(1)

if __name__ == "__main__":
    try:
        asyncio.run(start_broker())
    except KeyboardInterrupt:
        print("\nĐã dừng MQTT Broker.")
