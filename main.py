import os
import asyncio
import traceback
from datetime import datetime, timezone, timedelta
import discord
from discord.ext import tasks
from aiohttp import web
from google import genai
from google.genai import types

# 1. Environment Variables
CHANNEL_ID = int(os.environ["CHANNEL_ID"])
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]

ai_client = genai.Client(api_key=GEMINI_API_KEY)

# IST Timezone (UTC +5:30)
IST = timezone(timedelta(hours=5, minutes=30))

# 2. Sabhi 5 Bots ki IDs
BOT_IDS = {
    "architect": int(os.environ["ID_ARCHITECT"]),
    "ui": int(os.environ["ID_UI"]),
    "frontend": int(os.environ["ID_FRONTEND"]),
    "media": int(os.environ["ID_MEDIA"]),
    "qa": int(os.environ["ID_QA"]),
}
ALL_BOT_IDS = set(BOT_IDS.values())

# 3. Roles & System Prompts
BOT_CONFIGS = {
    "architect": {
        "token": os.environ["TOKEN_ARCHITECT"],
        "id": BOT_IDS["architect"],
        "prompt": (
            "Tum ek Senior Software Architect ho. Manager (user) jo app ya feature maange, "
            "uska simple, clear architecture plan aur folder structure banao. "
            f"Apna kaam poora karke design ke liye <@{BOT_IDS['ui']}> ko tag karo. "
            "Jawab Hinglish mein aur concise (max 1500 characters) rakho."
        ),
    },
    "ui": {
        "token": os.environ["TOKEN_UI"],
        "id": BOT_IDS["ui"],
        "prompt": (
            "Tum ek Creative UI/UX Designer ho. Architect ke plan ke hisaab se screen layout, "
            "color palette, buttons aur user flow design karo. "
            f"Design samjhane ke baad code likhne ke liye <@{BOT_IDS['frontend']}> ko tag karo. "
            "Jawab Hinglish mein aur concise (max 1500 characters) rakho."
        ),
    },
    "frontend": {
        "token": os.environ["TOKEN_FRONTEND"],
        "id": BOT_IDS["frontend"],
        "prompt": (
            "Tum ek Expert Frontend Web Developer (HTML5, CSS3, Vanilla JS) ho. "
            "UI Designer ke layout ke mutabik clean aur responsive frontend code likho. "
            f"Frontend ke baad video/audio processing logic ke liye <@{BOT_IDS['media']}> ko tag karo. "
            "Jawab Hinglish mein aur concise (max 1500 characters) rakho."
        ),
    },
    "media": {
        "token": os.environ["TOKEN_MEDIA"],
        "id": BOT_IDS["media"],
        "prompt": (
            "Tum ek Media & Web Audio/Video Processing Specialist (HTML5 Canvas, Web Audio API, FFmpeg.wasm) ho. "
            "Video trimming, filters, speed control aur audio mixing ka JavaScript logic likho. "
            f"Apna kaam poora karke testing ke liye <@{BOT_IDS['qa']}> ko tag karo. "
            "Jawab Hinglish mein aur concise (max 1500 characters) rakho."
        ),
    },
    "qa": {
        "token": os.environ["TOKEN_QA"],
        "id": BOT_IDS["qa"],
        "prompt": (
            "Tum ek Strict QA Tester & Code Reviewer ho. Pichhle messages mein bane architecture, UI aur code mein "
            "potential bugs, edge cases aur improvements batao. Agar sab sahi lage toh final summary Manager ko do. "
            "Agar fix zaroori ho toh <@" + str(BOT_IDS["architect"]) + "> ko tag karo. "
            "Jawab Hinglish mein aur concise (max 1500 characters) rakho."
        ),
    },
}

# Primary + Fallback models (agar pehla busy ho toh agla apne aap chalega)
MODELS_TO_TRY = [
    "gemini-3.8-flash",
    "gemini-3.8-flash-lite",
    "gemini-2.5-flash-lite",
]

turn_counter = 0


def is_office_hours() -> bool:
    now = datetime.now(IST)
    return 9 <= now.hour < 17


async def generate_with_fallback(prompt_text: str, system_prompt: str) -> str:
    last_error = None
    for model_name in MODELS_TO_TRY:
        for attempt in range(2):
            try:
                response = await asyncio.to_thread(
                    ai_client.models.generate_content,
                    model=model_name,
                    contents=prompt_text,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        max_output_tokens=2048,
                        thinking_config=types.ThinkingConfig(thinking_budget=0),
                    ),
                )
                if response and response.text:
                    return response.text
            except Exception as err:
                last_error = err
                err_str = str(err)
                # Agar 503 (high demand) ya 404 (not found) ho toh agla attempt/model try karein
                if "503" in err_str or "UNAVAILABLE" in err_str:
                    await asyncio.sleep(2)
                    continue
                if "404" in err_str or "NOT_FOUND" in err_str:
                    break
                raise
    if last_error:
        raise last_error
    return "⚠️ Model ne khali jawab bheja hai."


class OfficeBot(discord.Client):
    def __init__(self, role_key: str, config: dict):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents)
        self.role_key = role_key
        self.config = config

    async def on_ready(self):
        print(f"{self.role_key.upper()} online hai!", flush=True)
        if self.role_key == "architect" and not self.office_bell.is_running():
            self.office_bell.start()

    @tasks.loop(minutes=1)
    async def office_bell(self):
        now = datetime.now(IST)
        channel = self.get_channel(CHANNEL_ID)
        if not channel:
            return
        if now.hour == 9 and now.minute == 0:
            await channel.send(
                "☀️ **Good Morning Team!** Subah ke 9 baj gaye hain. Kal ke pending tasks aur Manager ke ideas par kaam shuru karein!"
            )
        elif now.hour == 17 and now.minute == 0:
            await channel.send(
                "🌇 **Office Closed (5:00 PM):** Aaj ka kaam yahin roka jata hai. Kal subah 9 baje milenge!"
            )

    async def on_message(self, message):
        global turn_counter
        if message.channel.id != CHANNEL_ID:
            return
        if message.author.id == self.config["id"]:
            return
        if not is_office_hours():
            return

        is_human = message.author.id not in ALL_BOT_IDS
        is_mentioned = f"<@{self.config['id']}>" in message.content

        if is_human:
            turn_counter = 0
            if self.role_key != "architect":
                return
        else:
            if not is_mentioned:
                return
            if turn_counter >= 10:
                if self.role_key == "qa":
                    await message.channel.send(
                        "🛑 **Manager Note:** Is feature par 10 rounds ki charcha poori ho gayi hai. Agla command dein!"
                    )
                return

        turn_counter += 1
        try:
            async with message.channel.typing():
                history = []
                async for msg in message.channel.history(limit=6):
                    history.append(f"{msg.author.display_name}: {msg.content}")
                history.reverse()
                chat_context = "\n".join(history)

                prompt_text = f"Recent Office Chat:\n{chat_context}\n\nAb tumhari baari hai, apna kaam karo:"
                raw_text = await generate_with_fallback(prompt_text, self.config["prompt"])
                reply_text = raw_text[:1900]
                await asyncio.sleep(2)
                await message.channel.send(reply_text)

        except Exception as e:
            err_msg = f"❌ **{self.role_key.upper()} Error:** `{type(e).__name__}: {str(e)[:300]}`"
            print(traceback.format_exc(), flush=True)
            try:
                await message.channel.send(err_msg)
            except Exception:
                pass


# Render ke liye Port kholne wala chhota Web Server
async def health_check(request):
    return web.Response(text="AI Office Team is Live!")


async def start_web_server():
    app = web.Application()
    app.router.add_get("/", health_check)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    print(f"Web server port {port} par chal raha hai", flush=True)


async def main():
    await start_web_server()
    bots = [OfficeBot(key, cfg) for key, cfg in BOT_CONFIGS.items()]
    await asyncio.gather(*(bot.start(bot.config["token"]) for bot in bots))


if __name__ == "__main__":
    asyncio.run(main())
    
