# tests/test_verificar_token_meta.py
import sys, os, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import verificar_token_meta as vt


def test_token_valido_sem_expiracao():
    ok, msg = vt.avaliar_token({"is_valid": True, "expires_at": 0})
    assert ok is True and "não expira" in msg


def test_token_valido_longe_de_expirar():
    daqui_30d = int(time.time()) + 30 * 86400
    ok, msg = vt.avaliar_token({"is_valid": True, "expires_at": daqui_30d})
    assert ok is True


def test_token_expirando_alerta():
    daqui_3d = int(time.time()) + 3 * 86400
    ok, msg = vt.avaliar_token({"is_valid": True, "expires_at": daqui_3d})
    assert ok is False and "expira" in msg.lower()


def test_token_invalido():
    ok, msg = vt.avaliar_token({"is_valid": False, "expires_at": 0})
    assert ok is False
