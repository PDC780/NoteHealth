"""One console owns and stops both application processes; never stops other apps."""
import argparse
from pathlib import Path
import socket
import subprocess
import sys
import time
import webbrowser

ROOT = Path(__file__).resolve().parent
PORTS = (8000, 8765, 8766, 8767)


def check_ports(ports=PORTS):
    for port in ports:
        try:
            with socket.socket() as sock:
                sock.bind(('0.0.0.0' if port == 8767 else '127.0.0.1', port))
        except OSError as exc:
            raise RuntimeError(f'Порт {port} занят или недоступен. Закройте ранее запущенный NoteHealth либо освободите порт и повторите запуск. Другие процессы не остановлены.') from exc


def wait_ready(processes, ports=PORTS, timeout=45):
    deadline = time.monotonic()+timeout
    while time.monotonic() < deadline:
        if any(p.poll() is not None for p in processes):
            raise RuntimeError('Один из компонентов завершился при запуске. Причина указана выше в консоли.')
        ready = True
        for port in ports:
            try:
                with socket.create_connection(('127.0.0.1',port),timeout=.2):
                    pass
            except OSError:
                ready = False
        if ready:
            return
        time.sleep(.2)
    raise RuntimeError('Компоненты не открыли все порты за 45 секунд. Проверьте сообщения выше и повторите запуск.')


def stop_owned(processes):
    for process in processes:
        if process.poll() is None:
            process.terminate()
    for process in processes:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Единый запуск NoteHealth')
    parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--check',action='store_true',help='Запустить, проверить доступность портов и завершить компоненты')
    args = parser.parse_args(argv)
    processes = []
    try:
        check_ports()
        command = [sys.executable,'-m','uvicorn','app:app','--host','127.0.0.1','--port','8000']
        if (ROOT/'.env').exists():
            command += ['--env-file',str(ROOT/'.env')]
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
        for cmd in (command, [sys.executable,str(ROOT/'viewer.py'),'--no-browser']):
            processes.append(subprocess.Popen(cmd,cwd=ROOT,creationflags=flags))
        wait_ready(processes)
        url='http://127.0.0.1:8000/start'
        print('NoteHealth готов: '+url+'\nДля завершения всех компонентов нажмите Ctrl+C.',flush=True)
        if args.check:
            return 0
        if not args.no_browser:
            webbrowser.open(url)
        while all(p.poll() is None for p in processes):
            time.sleep(.5)
        raise RuntimeError('Один из компонентов остановлен; остальные компоненты NoteHealth завершаются.')
    except KeyboardInterrupt:
        return 0
    except (RuntimeError,OSError) as exc:
        print(str(exc),file=sys.stderr)
        return 1
    finally:
        stop_owned(processes)


if __name__ == '__main__':
    sys.exit(main())
