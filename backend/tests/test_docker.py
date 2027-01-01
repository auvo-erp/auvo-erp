"""Docker: nginx-Einstellungen im Container. Den ganzen Ablauf prüft deploy/docker/rauchtest.py."""

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"
spec = importlib.util.spec_from_file_location("docker_nginx", DOCKER / "nginx.py")
nginx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nginx)


def test_docker_host_aus_der_routentabelle():
    table = (
        "Iface\tDestination\tGateway\neth0\t000011AC\t00000000\neth0\t00000000\t010011AC\t0003\n"
    )
    assert nginx.gateway(table) == "172.17.0.1"
    assert nginx.gateway("Iface\tDestination\tGateway\n") is None


def test_vertrauenswuerdige_proxys():
    assert nginx.trusted("", "172.17.0.1") == ["172.17.0.1"]
    assert nginx.trusted("10.0.0.5, 172.20.0.0/16", None) == ["10.0.0.5/32", "172.20.0.0/16"]
    for wrong in ("0.0.0.0/0", "::/0", "proxy.example.com", "1.2.3.4; evil"):
        with pytest.raises(ValueError):
            nginx.trusted(wrong, "172.17.0.1")


def test_portal_nur_mit_adresse():
    assert "listen 8081" not in nginx.render(["172.17.0.1"], "127.0.0.11", False)
    assert "listen 8081" in nginx.render(["172.17.0.1"], "127.0.0.11", True)


def test_gleiche_regeln_wie_ohne_docker():
    """Kopfzeilen und Grenzen in deploy/production und im Container dürfen nicht abweichen."""
    rules = re.compile(r"^\s*((?:add_header|limit_req|client_max_body_size|try_files) .*;)$", re.M)
    for name, part in (("nginx.conf", nginx.MAIN), ("nginx-portal.conf", nginx.PORTAL)):
        text = (ROOT / "deploy" / "production" / name).read_text()
        assert sorted(rules.findall(part)) == sorted(rules.findall(text)), name
