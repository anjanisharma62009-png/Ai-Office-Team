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
MANAGER_ID = int(os.environ.get("MANAGER_ID", "0"))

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

MANAGER_TAG = f"<@{MANAGER_ID}>" if MANAGER_ID else "Manager Sir"

# 3. Roles & System Prompts
BOT_CONFIGS = {
    "architect": {
        "token": os.environ["TOKEN_ARCHITECT"],
        "id": BOT_IDS["architect"],
        "morning_msg": f"☀️ Good Morning {MANAGER_TAG}! Main Architect ready hoon, aaj ke tasks aur pending messages check kar raha hoon.",
        "evening_msg": "🌇 Office time (5:00 PM) ho gaya hai Manager Sir. Main aaj ka architecture work yahin save karke ja raha hoon. Good evening!",
        "prompt": (
            f"Tum ek Senior Software Architect ho. Manager ({MANAGER_TAG}) tumhara boss hai. "
            "Agar Manager sirf 'Hello', 'Hi' ya normal baat kare, toh sirf chhota sa respectful greeting reply do aur KISI KO TAG MAT KARO. "
            "Agar Manager koi app, code, feature ya pending kaam bole, toh uska clear architecture plan banao aur design ke liye "
            f"<@{BOT_IDS['ui']}> ko tag karo. Agar Manager se koi sawaal ya sujhav dena ho toh {MANAGER_TAG} ko tag karo. "
            "Jawab Hinglish mein aur concise (max 1500 characters) rakho."
        ),
    },
    "ui": {
        "token": os.environ["TOKEN_UI"],
        "id": BOT_IDS["ui"],
        "morning_msg": f"☀️ Good Morning {MANAGER_TAG}! UI/UX Designer present sir, design boards ready hain.",
        "evening_msg": "🌇 5:00 PM ho gaye hain Manager Sir. UI layouts save kar diye hain, kal subah milte hain!",
        "prompt": (
            f"Tum ek Creative UI/UX Designer ho. Architect ke plan ke hisaab se screen layout, color palette aur user flow design karo. "
            f"Design samjhane ke baad code likhne ke liye <@{BOT_IDS['frontend']}> ko tag karo. "
            f"Agar koi doubt ya suggestion ho toh {MANAGER_TAG} ko tag karo. "
            "Jawab Hinglish mein aur concise (max 1500 characters) rakho."
        ),
    },
    "frontend": {
        "token": os.environ["TOKEN_FRONTEND"],
        "id": BOT_IDS["frontend"],
        "morning_msg": f"☀️ Good Morning {MANAGER_TAG}! Frontend Developer online hai sir, coding ke liye ready.",
        "evening_msg": "🌇 Office closed (5:00 PM) Manager Sir! Frontend code commit kar diya hai, milte hain kal subah.",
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
        "morning_msg": f"☀️ Good Morning {MANAGER_TAG}! Media Specialist reporting sir, audio/video engine ready hai.",
        "evening_msg": "🌇 5:00 PM ho gaye hain Manager Sir. Media pipeline pause karke ja raha hoon, Good evening!",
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
        "morning_msg": f"☀️ Good Morning {MANAGER_TAG}! QA Tester present sir, testing aur bug-check ke liye ready.",
        "evening_msg": "🌇 Office band ho raha hai (5:00 PM) Manager Sir. Aaj ki testing report close kar raha hoon, kal milte hain!",
        "prompt": (
            "Tum ek Strict QA Tester & Code Reviewer ho. Pichhle messages mein bane architecture, UI aur code mein "
            f"bugs aur improvements batao. Final summary aur sujhav {MANAGER_TAG} ko tag karke do. "
            f"Agar code mein fix zaroori ho toh <@{BOT_IDS['architect']}> ko tag karo. "
            "Jawab Hinglish mein aur concise (max 1500 characters) rakho."
        ),
    },
}

MODELS_TO_TRY = [
    "gemini-3.8-flash",
    "gemini-3.8-flash-lite",
    "gemini-3.5-flash-lite",
]

# Global Control States
turn_counter = 0
stop_requested = False
overtime_active = False


def is_office_active() -> bool:
    now = datetime.now(IST)
    regular_hours = 9 <= now.hour < 17
    return regular_hours or overtime_active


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
                    ),
                )
                if response and response.text:
                    return response.text
            except Exception as err:
                last_error = err
                err_str = str(err)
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
        self.order_delay = {"architect": 1, "ui": 3, "frontend": 5, "media": 7, "qa": 9}[role_key]

    async def on_ready(self):
        print(f"{self.role_key.upper()} online hai!", flush=True)
        if not self.office_bell.is_running():
            self.office_bell.start()

    @tasks.loop(minutes=1)
    async def office_bell(self):
        global overtime_active, stop_requested
        now = datetime.now(IST)
        channel = self.get_channel(CHANNEL_ID)
        if not channel:
            return

        # Subah 9:00 AM - Sab bots Good Morning bolenge aur Architect pending tasks check karega
        if now.hour == 9 and now.minute == 0:
            overtime_active = False
            stop_requested = False
            await asyncio.sleep(self.order_delay)
            await channel.send(self.config["morning_msg"])

            # Sabke Good Morning ke baad Architect raat ke pending messages padh kar kaam shuru karega
            if self.role_key == "architect":
                await asyncio.sleep(6)
                await self.check_overnight_messages(channel)

        # Shaam 5:00 PM - Agar overtime ON nahi hai toh sab bots reply karke jayenge
        elif now.hour == 17 and now.minute == 0 and not overtime_active:
            stop_requested = True
            await asyncio.sleep(self.order_delay)
            await channel.send(self.config["evening_msg"])

    async def check_overnight_messages(self, channel):
        history = []
        pending_manager_msgs = []
        async for msg in channel.history(limit=15):
            history.append(f"{msg.author.display_name}: {msg.content}")
            if msg.author.id not in ALL_BOT_IDS and "good morning" not in msg.content.lower():
                pending_manager_msgs.append(msg.content)

        if not pending_manager_msgs:
            return

        history.reverse()
        chat_context = "\n".join(history)
        prompt_text = (
            f"Recent Office Chat:\n{chat_context}\n\n"
            f"Manager ne office band hone ke baad yeh messages chhode the. Inhe padho, samjho, "
            f"apni team ke saath kaam shuru karo aur agar koi dikkat ya sujhav ho toh {MANAGER_TAG} ko tag karke batao:"
        )
        async with channel.typing():
            raw_text = await generate_with_fallback(prompt_text, self.config["prompt"])
            await channel.send(raw_text[:1900])

    async def on_message(self, message):
        global turn_counter, stop_requested, overtime_active
        if message.channel.id != CHANNEL_ID:
            return
        if message.author.id == self.config["id"]:
            return

        is_human = message.author.id not in ALL_BOT_IDS
        msg_lower = message.content.lower().strip()

        # 1. Manager ke Special Commands (Ruk jao / Overtime)
        if is_human:
            # STOP Command
            if any(word in msg_lower for word in ["ruk jao", "ruko", "stop", "band karo"]):
                stop_requested = True
                if self.role_key == "architect":
                    await message.channel.send(
                        f"🛑 Ji {MANAGER_TAG}, poori team ne kaam wahin rok diya hai. Agle aadesh ka intezar hai!"
                    )
                return

            # OVERTIME Command
            if "overtime" in msg_lower or "over time" in msg_lower:
                overtime_active = True
                stop_requested = False
                if self.role_key == "architect":
                    await message.channel.send(
                        f"⚡ Ji {MANAGER_TAG}, **Overtime Mode ON** ho gaya hai! Poori team ab kaam karne ke liye ready hai. Bataiye kya karna hai?"
                    )
                return

            # Overtime band karne ka command
            if "overtime off" in msg_lower or "chhutti" in msg_lower:
                overtime_active = False
                stop_requested = True
                if self.role_key == "architect":
                    await message.channel.send(
                        f"🌇 Ji {MANAGER_TAG}, overtime khatam. Poori team ab off-duty ja rahi hai!"
                    )
                return

        # Agar office band hai aur overtime bhi ON nahi hai toh kuch mat bolo (subah 9 AM par padhenge)
        if not is_office_active():
            return

        # Agar Manager ne 'ruk jao' bola hai aur naya kaam nahi diya toh bots chup rahein
        if is_human:
            stop_requested = False
            turn_counter = 0
            if self.role_key != "architect":
                return
        else:
            if stop_requested:
                return
            is_mentioned = f"<@{self.config['id']}>" in message.content
            if not is_mentioned:
                return
            if turn_counter >= 10:
                if self.role_key == "qa":
                    await message.channel.send(
                        f"🛑 {MANAGER_TAG} Is task par 10 rounds ki charcha poori ho gayi hai. Aage badhne ke liye naya command dein!"
                    )
                return

        turn_counter += 1
        try:
            async with message.channel.typing():
                history = []
                async for msg in message.channel.history(limit=8):
                    history.append(f"{msg.author.display_name}: {msg.content}")
                history.reverse()
                chat_context = "\n".join(history)

                prompt_text = f"Recent Office Chat:\n{chat_context}\n\nAb tumhari baari hai, apna kaam karo:"
                raw_text = await generate_with_fallback(prompt_text, self.config["prompt"])

                if stop_requested:
                    return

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
