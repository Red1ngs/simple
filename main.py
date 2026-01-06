import asyncio
import aiohttp
from aiohttp_socks import ProxyConnector
from proxy_system.tor_engine import TorEngine

async def worker(bot_id: int, proxy: str):
    """Функція роботи одного бота"""
    # rdns=True -> DNS запити теж йдуть через Tor (максимальна анонімність)
    connector = ProxyConnector.from_url(proxy, rdns=True)
    
    # Вимикаємо перевірку SSL, бо іноді Tor тупить з сертифікатами
    async with aiohttp.ClientSession(connector=connector) as session:
        try:
            start = asyncio.get_event_loop().time()
            # Тестовий сайт
            async with session.get("http://httpbin.org/ip", timeout=15) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    ping = (asyncio.get_event_loop().time() - start) * 1000
                    print(f"✅ [Bot #{bot_id}] IP: {data.get('origin')} | Ping: {ping:.0f}ms")
                else:
                    print(f"⚠️ [Bot #{bot_id}] Status: {resp.status}")
        except Exception as e:
            print(f"❌ [Bot #{bot_id}] Error: {str(e)[:50]}...")

async def main():
    # 1. Ініціалізація (сам скачає, якщо нема)
    engine = TorEngine(count=3)
    
    try:
        # 2. Запуск рою
        engine.start()
        proxies = engine.get_proxies()
        
        print("\n--- 🏁 Раунд 1: Перевірка IP ---")
        tasks = [worker(i, p) for i, p in enumerate(proxies)]
        await asyncio.gather(*tasks)
        
        print("\n--- ♻️ Зміна IP (всім одразу) ---")
        # Міняємо IP для кожного бота
        for i in range(len(proxies)):
            engine.renew_ip(i)
        
        print("⏳ Чекаємо 5 сек на перебудову схем...")
        await asyncio.sleep(5)
        
        print("\n--- 🏁 Раунд 2: Нові IP ---")
        tasks = [worker(i, p) for i, p in enumerate(proxies)]
        await asyncio.gather(*tasks)

    finally:
        # 3. Гарантована зупинка
        engine.stop()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass # Тихо виходимо при Ctrl+C