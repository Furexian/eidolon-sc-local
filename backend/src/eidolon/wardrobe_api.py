"""Per-user wear state and the full-length reference rendered by the stand viewer."""

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel

from eidolon.assembly import Backend
from eidolon.sessions import DeviceTimezone, UserId


class Choice(BaseModel):
    outfit_id: str
    revision: int
    importing: bool = False


def add_wardrobe_routes(app: FastAPI, backend: Backend) -> None:
    path = "/api/characters/{character_id}/wardrobe"
    wardrobe = backend.photos.wardrobe

    def character(character_id):
        found = backend.characters.get(character_id)
        if found is None:
            raise HTTPException(404, "没有这位角色")
        return found

    @app.get(path)
    async def get(character_id: str, user_id: UserId, response: Response, after: int | None = None,
                  timezone: DeviceTimezone = None) -> dict:
        response.headers["Cache-Control"] = "private, no-store"
        who = character(character_id)
        if wardrobe is None:
            return {"managed": False}
        state = await wardrobe.poll(user_id, who, after, timezone)
        return {"managed": True, **state.public()}

    @app.put(path)
    async def choose(character_id: str, user_id: UserId, choice: Choice, timezone: DeviceTimezone = None) -> dict:
        if wardrobe is None:
            raise HTTPException(404)
        try:
            state = await wardrobe.manual(user_id, character(character_id), choice.outfit_id,
                                          choice.revision, choice.importing, timezone)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if state.id != choice.outfit_id:
            raise HTTPException(409, "衣装已变更，请重新选择")
        return {"managed": True, **state.public()}

    @app.put(path + "/reference", status_code=204)
    async def reference(character_id: str, user_id: UserId, revision: int, request: Request,
                        timezone: DeviceTimezone = None) -> Response:
        if wardrobe is None:
            raise HTTPException(404)
        state = await wardrobe.state(user_id, character(character_id), timezone)
        if not state.id or state.revision != revision:
            raise HTTPException(409, "衣装已变更")
        if request.headers.get("content-type") != "image/png":
            raise HTTPException(415, "参考图须为 PNG")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 2_000_000:
                raise HTTPException(413, "参考图过大")
            raw.extend(chunk)
        try:
            saved = await wardrobe.save_reference(state, bytes(raw))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not saved:
            raise HTTPException(409, "衣装已变更")
        return Response(status_code=204)
