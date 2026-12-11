"""本地版的账号接口：回答「我是谁」，以及设置页里「主动联系」「周期」两个开关。

原来的版本还带着登录第三方账号、解绑、数据包导出/导入、删除账号这些
多人服务器才用得上的接口；本地单人部署里全都不需要，这里整个去掉。
两个开关原本也挂在这里，整理时被一起删了，前端仍在调用（PUT 会 404），现补回。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, StrictBool

from eidolon.cycles import CyclesOff
from eidolon.own_keys import BroughtKeys
from eidolon.reach_outs import ReachOutsOff
from eidolon.sessions import SignedIn, UserId


class OwnKeysInput(BaseModel):
    """浏览器自带的密钥（本地版不再使用，保留类型以免接口签名报错）。"""
    model_config = {"extra": "allow"}
    llm: Any = None
    tts: Any = None
    stt: Any = None
    image: Any = None

    def brought(self) -> BroughtKeys:
        """本地版一律用 `.env` 里的密钥：浏览器里存着旧的自带密钥时也忽略，不再因为
        这里缺少 `brought()` 让对话、通话、酒吧请求报 500。"""
        return BroughtKeys()


class Switch(BaseModel):
    on: StrictBool  # 只认 true/false，"no"、"1" 之类直接 422


def add_account_routes(app, backend) -> None:
    router = APIRouter()

    @router.get("/api/account")
    async def account(user: SignedIn) -> dict:
        """本地唯一的那位用户：前端开屏时读它。两个开关报真实状态；
        None 表示整个功能在配置里关着，前端就不显示对应的设置页。"""
        return {
            "id": user.id,
            "name": user.name,
            "sign_in_methods": [],
            "is_admin": False,
            "exempting_keys": [],
            "reach_outs": await backend.reach_outs.switch_of(user.id),
            "cycles": await backend.cycles.switch_of(user.id),
            "sponsor_version": None,
        }

    @router.put("/api/account/reach-outs", status_code=204)
    async def switch_reach_outs(body: Switch, user_id: UserId) -> Response:
        """「主动联系」总开关：对所有角色生效，从下一次检查起。"""
        try:
            await backend.reach_outs.switch(user_id, body.on)
        except ReachOutsOff:
            raise HTTPException(409, "主动联系在配置里关着，无法单独打开") from None
        return Response(status_code=204)

    @router.put("/api/account/cycles", status_code=204)
    async def switch_cycles(body: Switch, user_id: UserId) -> Response:
        """「周期」总开关：对所有角色生效，从下一轮对话起。"""
        try:
            await backend.cycles.switch(user_id, body.on)
        except CyclesOff:
            raise HTTPException(409, "周期在配置里关着，无法单独打开") from None
        return Response(status_code=204)

    app.include_router(router)
