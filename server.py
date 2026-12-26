import os
from aiohttp import web
from dotenv import load_dotenv
from bot import BotManager

load_dotenv()
manager = BotManager()

def authorized(request):
    secret = os.getenv("API_SECRET", "").strip()
    if not secret:
        return True
    return request.headers.get("X-API-Secret", "") == secret

@web.middleware
async def auth_middleware(request, handler):
    if request.path == "/health":
        return await handler(request)
    if not authorized(request):
        return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)
    return await handler(request)

async def body_json(request):
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

async def health(request):
    return web.json_response({"ok": True, "service": "discord-bot-backend"})

async def connect(request):
    data = await body_json(request)
    client_id = str(data.get("client_id", "penguinmod"))
    manager.register_client(client_id)
    return web.json_response({"ok": True, "client_id": client_id})

async def bot_start(request):
    result = await manager.start()
    return web.json_response(result, status=200 if result["ok"] else 500)

async def bot_stop(request):
    result = await manager.stop()
    return web.json_response(result)

async def bot_status(request):
    return web.json_response(manager.status())

async def bot_username(request):
    return web.json_response(manager.username())

async def guild_member_count(request):
    guild_id = request.query.get("guild_id")
    if not guild_id:
        return web.json_response({"ok": False, "error": "Missing guild_id"}, status=400)
    return web.json_response(manager.member_count(guild_id))

async def channel_name(request):
    channel_id = request.query.get("channel_id")
    if not channel_id:
        return web.json_response({"ok": False, "error": "Missing channel_id"}, status=400)
    return web.json_response(manager.channel_name(channel_id))

async def register_command(request):
    data = await body_json(request)
    result = await manager.register_command(data)
    return web.json_response(result, status=200 if result["ok"] else 400)

async def events_next(request):
    client_id = request.query.get("client_id", "penguinmod")
    timeout = request.query.get("timeout", "20")
    try:
        timeout = max(0, min(int(timeout), 25))
    except ValueError:
        timeout = 20
    event = await manager.next_event(client_id, timeout)
    return web.json_response({"ok": True, "event": event})

async def command_reply(request):
    data = await body_json(request)
    result = await manager.reply_to_command(data)
    return web.json_response(result, status=200 if result["ok"] else 400)

async def bot_send(request):
    data = await body_json(request)
    result = await manager.send_message(data)
    return web.json_response(result, status=200 if result["ok"] else 400)

def create_app():
    app = web.Application(middlewares=[auth_middleware])
    app.add_routes([
        web.get("/health", health),
        web.post("/connect", connect),
        web.post("/bot/start", bot_start),
        web.post("/bot/stop", bot_stop),
        web.get("/bot/status", bot_status),
        web.get("/bot/username", bot_username),
        web.get("/guild/member-count", guild_member_count),
        web.get("/channel/name", channel_name),
        web.post("/bot/commands/register", register_command),
        web.get("/events/next", events_next),
        web.post("/bot/commands/reply", command_reply),
        web.post("/bot/send", bot_send),
    ])
    return app

if __name__ == "__main__":
    host = os.getenv("API_HOST", "0.0.0.0")
    port = int(os.getenv("PORT", os.getenv("API_PORT", "8080")))
    web.run_app(create_app(), host=host, port=port)
