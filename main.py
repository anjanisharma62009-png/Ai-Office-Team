import os
import asyncio
from datetime import datetime
import pytz
import discord
from discord.ext import tasks
from google import genai
from google.genai import types
from aiohttp import web

# Gemini AI Setup
ai_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
CHANNEL_ID = int(os.environ["CHANNEL_ID"])
IST = pytz.timezone("Asia/Kolkata")

# Paanchon Bots ki Details aur Unke Kaam
BOT_CONFIGS = {
    "architect": {
        "token": os.environ["TOKEN_ARCHITECT"],
        "id": int(os.environ["ID_ARCHITECT"]),
        "prompt": (
            "Tum Editing App team ke Product Architect ho. Manager (insaan) jo feature bataye, "
            "uska chhota aur clear technical plan banao. Kaam aage badhane ke liye apne jawab ke "
            f"aakhir mein UI Designer ko tag karo is tarah: <@{os.environ['ID_UI']}>. Jawab chhota aur point-to-point rakho."
        ),
    },
    "ui": {
        "token": os.environ["TOKEN_UI"],
        "id": int(os.environ["ID_UI"]),
        "prompt": (
            "Tum UI/UX Designer ho. Architect ka plan padhkar Editing App ki screen, buttons aur colors ka "
            "design batao. Phir coding shuru karne ke liye apne jawab ke aakhir mein Frontend Dev ko tag karo "
            f"is tarah: <@{os.environ['ID_FRONTEND']}>. Jawab chhota rakho."
        ),
    },
    "frontend": {
        "token": os.environ["TOKEN_FRONTEND"],
        "id": int(os.environ["ID_FRONTEND"]),
        "prompt": (
            "Tum Frontend Developer ho. UI Design ke hisab se app screen ka clean code ya structure likho. "
            "Video editing features jodne ke liye jawab ke aakhir mein Media Dev ko tag karo "
            f"is tarah: <@{os.environ['ID_MEDIA']}>."
        ),
    },
    "media": {
        "token": os.environ["TOKEN_MEDIA"],
        "id": int(os.environ["ID_MEDIA"]),
        "prompt": (
            "Tum Media Engine Developer ho. Video trim, filters, audio sync aur export ka logic/code likho. "
            "Testing ke liye jawab ke aakhir mein QA Tester ko tag karo "
            f"is tarah: <@{os.environ['ID_QA']}>."
        ),
    },
    "qa": {
        "token": os.environ["TOKEN_QA"],
        "id": int(os.environ["ID_QA"]),
        "prompt": (
            "Tum QA Tester ho. Pichhle codes mein bugs ya kamiyan check karo. Agar koi galti hai toh "
            f"<@{os.environ['ID_FRONTEND']}> ya <@{os.environ['ID_MEDIA']}> ko tag karke sudharne ko bolo. "
            "Agar sab sahi hai toh kisi bot ko tag mat karo aur Manager ko final report dekar kaam khatam karo."
        ),
    },
}

ALL_BOT_IDS = {cfg["id"] for cfg in BOT_CONFIGS.values()}
turn_counter = 0

def is_office_hours():
    now = datetime.now(IST)
    return 9 <= now.hour < 17

class OfficeBot(discord.Client):
    def __init__(self, role_key, config):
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
                f"🌅 **Good Morning Team!** Subah ke 9 baj gaye hain. Kal ke pending tasks aur Manager ke ideas par kaam shuru karein! <@{os.environ['ID_UI']}>"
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
                    await message.channel.send("⏸️ **Manager Note:** Is feature par 10 rounds ki charcha poori ho gayi hai. Agla command dein.")
                return

        turn_counter += 1
        async with message.channel.typing():
            history = []
            async for msg in message.channel.history(limit=6):
                history.append(f"{msg.author.display_name}: {msg.content}")
            history.reverse()
            chat_context = "\n".join(history)

            response = await asyncio.to_thread(
                ai_client.models.generate_content,
                model="gemini-2.5-flash",
                contents=f"Recent Office Chat:\n{chat_context}\n\nAb tumhari baari hai, apna kaam karo:",
                config=types.GenerateContentConfig(
                    system_instruction=self.config["prompt"],
                    max_output_tokens=2048,
              thinking_config=types.ThinkingConfig(thinking_budget=0),
                    
                ),
            )
            reply_text = response.text[:1900]
            await asyncio.sleep(3)
            await message.channel.send(reply_text)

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
