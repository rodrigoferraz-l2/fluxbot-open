"""Plugin pytest: bloqueia conexões de rede no comando de QA operacional."""
import socket


def pytest_configure(config):
    def bloqueado(*args, **kwargs):
        raise RuntimeError('QA operacional não permite conexão de rede')
    socket.socket.connect = bloqueado
    socket.socket.connect_ex = bloqueado
    socket.create_connection = bloqueado
