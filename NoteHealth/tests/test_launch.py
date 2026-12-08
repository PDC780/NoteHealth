import socket
import subprocess
import pytest
import launch


def test_occupied_port_is_reported_without_killing_owner():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));sock.listen()
        port=sock.getsockname()[1]
        with pytest.raises(RuntimeError,match=str(port)):
            launch.check_ports((port,))
        with socket.create_connection(('127.0.0.1',port),timeout=1):pass


def test_failed_child_is_not_reported_ready():
    class Process:
        def poll(self):return 1
    with pytest.raises(RuntimeError,match='завершился'):
        launch.wait_ready([Process()],ports=(),timeout=1)


def test_owned_process_cleanup_and_timeout():
    class Process:
        def __init__(self):self.actions=[]
        def poll(self):return None
        def terminate(self):self.actions.append('terminate')
        def kill(self):self.actions.append('kill')
        def wait(self,timeout):
            if 'kill' not in self.actions:raise subprocess.TimeoutExpired('fixture',timeout)
            self.actions.append('wait')
    child=Process();launch.stop_owned([child])
    assert child.actions==['terminate','kill','wait']


def test_partial_start_failure_stops_started_child(monkeypatch):
    child=object();created=[];stopped=[]
    monkeypatch.setattr(launch,'check_ports',lambda:None)
    def spawn(*args,**kwargs):
        if created:raise OSError('synthetic spawn error')
        created.append(child);return child
    monkeypatch.setattr(launch.subprocess,'Popen',spawn)
    monkeypatch.setattr(launch,'stop_owned',lambda ps:stopped.extend(ps))
    assert launch.main(['--no-browser'])==1
    assert stopped==[child]


def test_start_page_links():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from integration import router
    app=FastAPI();app.include_router(router)
    with TestClient(app) as client:
        response=client.get('/start')
        assert response.status_code==200
        for path in ['/inventory','/','/valuation']:
            assert f'href="{path}"' in response.text
        assert 'href="/market"' not in response.text
        assert 'href="/hardware"' not in response.text
        assert response.text.count('<article>') == 3
