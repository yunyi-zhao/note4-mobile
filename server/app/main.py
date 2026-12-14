"""FastAPI 入口。

  python run_server.py --data <数据文件夹>     # 监听 0.0.0.0:8781，设备和手机都在局域网里访问
  浏览器（本机）：http://127.0.0.1:8781

访问控制：本机（127.0.0.1）直接放行；局域网里的手机第一次需要带 ?t=<设备令牌> 打开（设置页里的“手机访问地址”），
之后靠 cookie；设备接口单独校验 X-Device-Token。
"""

from __future__ import annotations

import hmac
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from . import claude_watch, db, device_api, fontpack, netinfo, ota, product, web

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("fridge")

PORT = int(os.environ.get("FRIDGE_PORT", str(product.DEFAULT_PORT)))
COOKIE = "fridge_auth"
_LOOPBACK = {"127.0.0.1", "::1"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.apply_profile_env()  # FRIDGE_PROFILE=work（run_server.py 设的）
    log.info("database: %s", db.db_path())
    token = db.ensure_device_token()
    try:
        img = ota.publish_bundled()  # 工作版安装包里带的通用固件
        if img:
            log.info("published bundled firmware %s", img.version)
    except (OSError, ValueError) as exc:
        log.warning("bundled firmware not published: %s", exc)
    claude_watch.forget_before_boot()  # 重启过（可能换了系统）：上次开机时的 Claude Code 会话都不在了
    if os.environ.get("FRIDGE_NO_MDNS") != "1":
        netinfo.start_mdns(PORT)
    if os.environ.get("FRIDGE_NO_BACKGROUND") != "1":
        claude_watch.start_checker()  # Claude Code 做完 / 等你确认时给设备发提醒
        fontpack.font_pack(wait=False)  # 设备离线时用的中文字库：第一次要画几秒，提前在后台画好
    log.info("profile: %s, mDNS name: %s.local", db.profile(), netinfo.mdns_host())
    log.info("web (this PC):  http://127.0.0.1:%d", PORT)
    log.info("phone:          %s/?t=%s", netinfo.base_url(PORT), token)
    yield
    netinfo.stop_mdns()


app = FastAPI(title=product.NAME, lifespan=lifespan)


@app.middleware("http")
async def lan_auth(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/device/"):
        return await call_next(request)  # 设备接口由 X-Device-Token 校验
    host = request.client.host if request.client else ""
    if host in _LOOPBACK:
        return await call_next(request)
    token = db.get_setting("device_token")
    given = request.query_params.get("t")
    if given and hmac.compare_digest(given, token):
        resp = RedirectResponse(path, status_code=303)
        resp.set_cookie(COOKIE, token, max_age=3600 * 24 * 365, httponly=True, samesite="lax")
        return resp
    cookie = request.cookies.get(COOKIE, "")
    if cookie and hmac.compare_digest(cookie, token):
        return await call_next(request)
    return HTMLResponse(
        "<meta name=viewport content='width=device-width'><p style='font:16px sans-serif;padding:20px'>"
        "请在电脑上打开设置页，用里面的“手机访问地址”。</p>",
        status_code=401,
    )


app.include_router(device_api.router)
app.include_router(web.router)


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}
