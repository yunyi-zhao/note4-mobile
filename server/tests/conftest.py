import os
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["FRIDGE_NO_MDNS"] = "1"
os.environ["FRIDGE_NO_BACKGROUND"] = "1"  # 测试里不要后台线程去访问真实天气接口
os.environ["FRIDGE_NO_AGENT"] = "1"  # 不开真的 Claude Code 会话（小票核对网站）


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setenv("FRIDGE_DB", str(tmp_path / "fridge.db"))
    # 仓库里的 server/bundled_firmware 有真固件：测试里默认当成没带固件（要用的测试自己换）
    from app import ota
    monkeypatch.setattr(ota, "BUNDLE_DIR", tmp_path / "no-bundled-firmware")
    yield tmp_path / "fridge.db"


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        yield c


@pytest.fixture
def device_headers():
    from app import db
    return {"X-Device-Token": db.get_setting("device_token"), "X-Device-Id": "test-dev",
            "X-Battery": "77", "X-Charging": "0", "X-Fw": "0.1.0"}


def sine(rate: int, freq: float, seconds: float, amp: float = 0.4) -> np.ndarray:
    t = np.arange(int(rate * seconds)) / rate
    return (np.sin(2 * np.pi * freq * t) * amp * 32767).astype(np.int16)
