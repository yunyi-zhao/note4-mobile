from app import firmware_config


def test_write_and_read_roundtrip(tmp_path):
    (tmp_path / "main").mkdir()
    ssid, password = '家里的 "WiFi"', r"p@ss\word"
    assert firmware_config.write(tmp_path, ssid, password) is True
    values = firmware_config.read_values(tmp_path)
    assert values["FRIDGE_WIFI_SSID"] == ssid
    assert values["FRIDGE_WIFI_PASSWORD"] == password
    assert values["FRIDGE_SERVER_PORT"] == "8780"
    assert values["FRIDGE_DEVICE_TOKEN"]
    # 同样内容不重写（否则每次都会触发重新编译）
    assert firmware_config.write(tmp_path, ssid, password) is False
    # 不传 Wi-Fi 时保留原值
    assert firmware_config.write(tmp_path) is False
    assert firmware_config.read_values(tmp_path)["FRIDGE_WIFI_SSID"] == ssid


def test_validate_wifi():
    assert firmware_config.validate_wifi("", "12345678")
    assert firmware_config.validate_wifi("x" * 33, "12345678")
    assert firmware_config.validate_wifi("家" * 11, "")  # 33 字节
    assert firmware_config.validate_wifi("home", "short")
    assert firmware_config.validate_wifi("home", "") is None
    assert firmware_config.validate_wifi("home", "12345678") is None


def test_extra_ssids_roundtrip(tmp_path):
    (tmp_path / "main").mkdir()
    firmware_config.write(tmp_path, "main-net", "12345678", ["备用 1", 'with "quote"', "main-net"])
    text = firmware_config.config_path(tmp_path).read_text(encoding="utf-8")
    assert '#define FRIDGE_WIFI_EXTRA_SSIDS {"备用 1", "with \\"quote\\""}' in text  # 和主网络同名的去掉
    assert firmware_config.read_extra_ssids(tmp_path) == ["备用 1", 'with "quote"']
    # 只改主 Wi-Fi（extra_ssids=None）时保留备用列表
    firmware_config.write(tmp_path, "other", "12345678")
    assert firmware_config.read_extra_ssids(tmp_path) == ["备用 1", 'with "quote"']
    firmware_config.write(tmp_path, extra_ssids=[])
    assert firmware_config.read_extra_ssids(tmp_path) == []
    assert "#define FRIDGE_WIFI_EXTRA_SSIDS {}" in firmware_config.config_path(tmp_path).read_text(encoding="utf-8")


def test_old_config_without_extra_line(tmp_path):
    (tmp_path / "main").mkdir()
    firmware_config.config_path(tmp_path).write_text('#define FRIDGE_WIFI_SSID "a"\n', encoding="utf-8")
    assert firmware_config.read_extra_ssids(tmp_path) == []


def test_parse_and_validate_ssid_list():
    assert firmware_config.parse_ssid_list(" A, B，C、 D\nA ,, ") == ["A", "B", "C", "D"]
    assert firmware_config.parse_ssid_list("") == []
    assert firmware_config.validate_extra_ssids(["x" * 33])
    assert firmware_config.validate_extra_ssids([str(i) for i in range(9)])
    assert firmware_config.validate_extra_ssids(["Home-2.4G", "Home-Ext"]) is None
