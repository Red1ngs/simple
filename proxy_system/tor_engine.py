import os
import sys
import shutil
import platform
import subprocess
import tarfile
import urllib.request
import time
import socket
import logging
import atexit
from typing import List

# Налаштування логування
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] TorEngine: %(message)s")
logger = logging.getLogger("TorEngine")

# Залежності
try:
    from stem import Signal
    from stem.control import Controller
except ImportError:
    logger.error("Бібліотеку 'stem' не знайдено. Встановіть: uv add stem")
    sys.exit(1)

# Версія Tor
TOR_VERSION = "14.0.4"

class TorEngine:
    def __init__(self, count: int = 3, base_socks_port: int = 9000, data_dir_name: str = "tor_data"):
        self.count = count
        self.base_socks_port = base_socks_port
        self.base_control_port = base_socks_port + 1
        
        # Шляхи
        self.base_dir = os.path.dirname(os.path.abspath(__file__))
        self.bin_dir = os.path.join(self.base_dir, "tor_bin")
        self.data_dir = os.path.join(self.base_dir, data_dir_name)
        
        self.os_type = platform.system()
        self.processes: List[subprocess.Popen] = []
        
        # Визначаємо шляхи до файлів
        if self.os_type == "Windows":
            self.tor_exe = os.path.join(self.bin_dir, "Tor", "tor.exe")
            # Шляхи до GeoIP (важливо для Windows!)
            self.geoip = os.path.join(self.bin_dir, "Data", "Tor", "geoip")
            self.geoip6 = os.path.join(self.bin_dir, "Data", "Tor", "geoip6")
        elif self.os_type == "Linux":
            self.tor_exe = os.path.join(self.bin_dir, "tor", "tor")
            self.geoip = None # На Linux часто вбудовано або не критично
            self.geoip6 = None
        else:
            raise RuntimeError(f"ОС {self.os_type} поки не підтримується автоматично.")

        atexit.register(self.stop)
        self._ensure_tor_installed()

    def _ensure_tor_installed(self):
        """Перевіряє наявність Tor, скачує та розпаковує за потреби"""
        if os.path.exists(self.tor_exe):
            return

        logger.info(f"Tor не знайдено. Завантаження версії {TOR_VERSION} для {self.os_type}...")
        
        # Видаляємо стару папку bin, якщо є, щоб уникнути конфліктів
        if os.path.exists(self.bin_dir):
            shutil.rmtree(self.bin_dir)
        os.makedirs(self.bin_dir, exist_ok=True)

        if self.os_type == "Windows":
            url = f"https://archive.torproject.org/tor-package-archive/torbrowser/{TOR_VERSION}/tor-expert-bundle-windows-x86_64-{TOR_VERSION}.tar.gz"
        elif self.os_type == "Linux":
            url = f"https://archive.torproject.org/tor-package-archive/torbrowser/{TOR_VERSION}/tor-expert-bundle-linux-x86_64-{TOR_VERSION}.tar.gz"
        
        archive_path = os.path.join(self.bin_dir, "tor.tar.gz")

        try:
            urllib.request.urlretrieve(url, archive_path)
            logger.info("Розпакування архіву...")
            
            with tarfile.open(archive_path, "r:gz") as tar:
                if hasattr(tarfile, 'data_filter'):
                    tar.extractall(path=self.bin_dir, filter='data')
                else:
                    tar.extractall(path=self.bin_dir)
            
            os.remove(archive_path)
            
            if self.os_type == "Linux":
                os.chmod(self.tor_exe, 0o755)
                
            logger.info("✅ Tor успішно встановлено.")

        except Exception as e:
            logger.error(f"Помилка встановлення Tor: {e}")
            if os.path.exists(self.bin_dir):
                shutil.rmtree(self.bin_dir)
            raise

    def _is_port_open(self, host, port):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.1)
            return s.connect_ex((host, port)) == 0

    def start(self):
        if self.processes:
            return

        logger.info(f"🚀 Запуск {self.count} потоків Tor...")
        
        if os.path.exists(self.data_dir):
            try:
                shutil.rmtree(self.data_dir)
            except PermissionError:
                logger.warning("Не вдалося очистити data_dir (файли зайняті).")
        
        os.makedirs(self.data_dir, exist_ok=True)

        for i in range(self.count):
            socks_port = self.base_socks_port + (i * 2)
            control_port = self.base_control_port + (i * 2)
            instance_dir = os.path.join(self.data_dir, f"inst_{i}")
            os.makedirs(instance_dir, exist_ok=True)

            # --- ВАЖЛИВЕ ВИПРАВЛЕННЯ ДЛЯ WINDOWS ---
            # Tor Config не любить зворотні слеші "\", треба замінити на "/"
            safe_data_dir = instance_dir.replace("\\", "/")
            
            geoip_config = ""
            if self.os_type == "Windows" and os.path.exists(self.geoip):
                safe_geoip = self.geoip.replace("\\", "/")
                safe_geoip6 = self.geoip6.replace("\\", "/")
                geoip_config = f"GeoIPFile {safe_geoip}\nGeoIPv6File {safe_geoip6}"

            torrc_content = f"""
SocksPort {socks_port}
ControlPort {control_port}
DataDirectory {safe_data_dir}
CookieAuthentication 1
Log notice file {safe_data_dir}/tor.log
{geoip_config}
"""
            torrc_path = os.path.join(instance_dir, "torrc")
            with open(torrc_path, "w", encoding="utf-8") as f:
                f.write(torrc_content)

            # Запуск процесу
            cmd = [self.tor_exe, "-f", torrc_path]
            
            creationflags = 0
            if self.os_type == "Windows":
                creationflags = subprocess.CREATE_NO_WINDOW

            try:
                # Відкриваємо лог файл, щоб бачити помилки запуску, якщо вони будуть
                p = subprocess.Popen(
                    cmd,
                    # Вимикаємо вивід у консоль, бо ми пишемо в файл tor.log (налаштовано в torrc)
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=creationflags
                )
                self.processes.append(p)
            except Exception as e:
                logger.error(f"Не вдалося запустити процес #{i}: {e}")

        # Перевірка запуску
        logger.info("⏳ Очікування ініціалізації мережі (це може зайняти до 45 сек при першому запуску)...")
        
        all_ready = False
        # Чекаємо довше (450 * 0.1 = 45 сек), бо перший запуск створює ключі
        for _ in range(450): 
            ready_count = 0
            for i in range(self.count):
                port = self.base_socks_port + (i * 2)
                if self._is_port_open("127.0.0.1", port):
                    ready_count += 1
            
            if ready_count == self.count:
                all_ready = True
                break
            time.sleep(0.1)

        if all_ready:
            logger.info("✅ Всі Tor-клієнти готові до роботи!")
        else:
            logger.error("⚠️ Тайм-аут! Tor не запустився. Перевірте файли tor.log у папці tor_data/inst_X/")
            self.stop()
            sys.exit(1)

    def stop(self):
        if not self.processes:
            return
        logger.info("🛑 Зупинка TorEngine...")
        for p in self.processes:
            if p.poll() is None:
                p.terminate()
        time.sleep(0.5)
        for p in self.processes:
            if p.poll() is None:
                p.kill()
        self.processes = []
        try:
            if os.path.exists(self.data_dir):
                shutil.rmtree(self.data_dir, ignore_errors=True)
        except:
            pass

    def get_proxies(self) -> List[str]:
        return [f"socks5://127.0.0.1:{self.base_socks_port + i*2}" for i in range(self.count)]

    def renew_ip(self, index: int) -> bool:
        control_port = self.base_control_port + (index * 2)
        try:
            with Controller.from_port(port=control_port) as controller:
                controller.authenticate()
                controller.signal(Signal.NEWNYM)
            logger.info(f"♻️ Сигнал NEWNYM відправлено боту #{index}")
            return True
        except Exception as e:
            logger.error(f"Помилка зміни IP для бота #{index}: {e}")
            return False