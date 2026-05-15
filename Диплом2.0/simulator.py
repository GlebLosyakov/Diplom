import asyncio
import httpx
import random
import uuid
import time

API_URL = "http://127.0.0.1:8000"
EXP_NAME = "button_color_test"
TOTAL_USERS = 1000 # Для начала попробуй 1000, потом увеличь
CONCURRENCY_LIMIT = 5 # Сколько запросов отправлять одновременно

async def simulate_user(client, semaphore):
    async with semaphore:
        user_id = str(uuid.uuid4())
        
        # 1. Получаем вариант (имитируем заход на сайт)
        # Этот эндпоинт в твоем main.py уже логирует 'view'
        try:
            resp = await client.get(f"{API_URL}/client_config/{EXP_NAME}?user_id={user_id}")
            data = resp.json()
            variant = data['variant']

            # Имитируем логику: Вариант B нравится людям больше (конверсия выше)
            # A - 10% кликов, B - 18% кликов
            p_click = 0.10 if variant == "A" else 0.18
            
            # 2. Имитируем 'view' (если твой config его не логирует сам)
            await client.post(f"{API_URL}/log_event", json={
                "user_id": user_id, "experiment_name": EXP_NAME,
                "variation": variant, "event_type": "view"
            })

            # 3. Решаем, кликнет ли пользователь
            if random.random() < p_click:
                await client.post(f"{API_URL}/log_event", json={
                    "user_id": user_id, "experiment_name": EXP_NAME,
                    "variation": variant, "event_type": "click"
                })
        except Exception as e:
            print(f"Ошибка: {e}")

async def run_simulation():
    semaphore = asyncio.Semaphore(CONCURRENCY_LIMIT)
    async with httpx.AsyncClient(timeout=None) as client:
        tasks = [simulate_user(client, semaphore) for _ in range(TOTAL_USERS)]
        start_time = time.time()
        print(f"🚀 Запуск симуляции {TOTAL_USERS} пользователей...")
        await asyncio.gather(*tasks)
        print(f"✅ Готово! Время выполнения: {round(time.time() - start_time, 2)} сек.")

if __name__ == "__main__":
    asyncio.run(run_simulation())