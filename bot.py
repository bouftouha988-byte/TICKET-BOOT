import asyncio
import json
import os
import re
import discord
from aiohttp import web
from discord import ui
from discord.ext import commands

os.chdir(os.path.dirname(os.path.abspath(__file__)))

# Render: Environment > DISCORD_TOKEN   |   Windows: start.bat asks for it
TOKEN = os.getenv("DISCORD_TOKEN", "").strip()

RULES_CHANNEL_ID = 1586423536615161879
SERVER_LINK = "https://rzcore.xyz.ci/"
STAFF_ROLE_NAME = "RZcore Staff"   # yetsna3 wa7dou ila ma kanch
PREFIX = "rzcore"                  # asm ta3 room: rzcore・1

# key: (label, arabic, emoji, category)
TYPES = {
    "bug": ("Bug report", "الابلاغ عن مشكلة", "🛠️", "Bug Tickets"),
    "partner": ("Partner", "الشراكة", "🤝", "Partner Tickets"),
    "prime": ("Prime Subscription", "اشتراك البرايم", "💎", "Prime Tickets"),
}
DATA_FILE = "data.json"
logo_emoji = "🎫"
lock = asyncio.Lock()


def load():
    try:
        with open(DATA_FILE, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"counter": 0, "tickets": {}}


def save(data):
    with open(DATA_FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(DATA_FILE + ".tmp", DATA_FILE)


async def staff_role(guild):
    role = discord.utils.get(guild.roles, name=STAFF_ROLE_NAME)
    return role or await guild.create_role(name=STAFF_ROLE_NAME, mentionable=True)


def is_staff(member):
    return member.guild_permissions.administrator or any(r.name == STAFF_ROLE_NAME for r in member.roles)


ALLOW = discord.PermissionOverwrite(view_channel=True, send_messages=True,
                                    read_message_history=True, attach_files=True)


class TicketView(ui.LayoutView):
    """Message li ykoun f room ta3 ticket."""

    def __init__(self, ticket=None, role_id=0):
        super().__init__(timeout=None)
        t = ticket or {"owner": 0, "kind": "bug", "number": 0, "claimed": None}
        label, arabic = TYPES[t["kind"]][:2]
        claim = ClaimButton()
        if t["claimed"]:
            claim.disabled, claim.label = True, "Claimed"
        items = [ui.TextDisplay("## New Ticket!")]
        rows = [
            ("👤 Member", f"<@{t['owner']}>"),
            ("🛠️ Ticket Admins", f"<@&{role_id}>"),
            ("🎫 Ticket Number", f"**{PREFIX}・{t['number']}**"),
            ("🔳 Ticket Section", f"**{label.lower()} | {arabic}**"),
        ]
        if t["claimed"]:
            rows.append(("✅ Claimed by", f"<@{t['claimed']}>"))
        for title, value in rows:
            items += [ui.Separator(), ui.TextDisplay(f"- {title}\n{value}")]
        items += [
            ui.Separator(),
            ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{t['kind']}.png")),
            ui.ActionRow(OptionsButton(), claim, CloseButton()),
        ]
        self.add_item(ui.Container(*items))


class ClaimButton(ui.Button):
    def __init__(self):
        super().__init__(label="Claim", emoji="✅", custom_id="rz:claim")

    async def callback(self, interaction: discord.Interaction):
        if not is_staff(interaction.user):
            return await interaction.response.send_message("Staff only.", ephemeral=True)
        async with lock:
            data = load()
            ticket = data["tickets"].get(str(interaction.channel_id))
            if not ticket or ticket["claimed"]:
                return await interaction.response.send_message("Already claimed or unknown ticket.", ephemeral=True)
            ticket["claimed"] = interaction.user.id
            save(data)
        role = await staff_role(interaction.guild)
        await interaction.response.edit_message(view=TicketView(ticket, role.id),
                                                allowed_mentions=discord.AllowedMentions.none())


class CloseButton(ui.Button):
    def __init__(self):
        super().__init__(label="Close", emoji="🔒", custom_id="rz:close")

    async def callback(self, interaction: discord.Interaction):
        ticket = load()["tickets"].get(str(interaction.channel_id))
        if not ticket or not (is_staff(interaction.user) or ticket["owner"] == interaction.user.id):
            return await interaction.response.send_message("You can't close this.", ephemeral=True)
        view = ui.View(timeout=60)
        confirm = ui.Button(label="Confirm close", style=discord.ButtonStyle.danger)

        async def do_close(i: discord.Interaction):
            await i.response.send_message("Closing...")
            await i.channel.delete(reason=f"Closed by {i.user}")
            async with lock:
                data = load()
                data["tickets"].pop(str(i.channel_id), None)
                save(data)

        confirm.callback = do_close
        view.add_item(confirm)
        await interaction.response.send_message("Close this ticket?", view=view, ephemeral=True)


class MemberSelect(ui.UserSelect):
    def __init__(self, add):
        self.add = add
        super().__init__(placeholder="Add a member" if add else "Remove a member")

    async def callback(self, interaction: discord.Interaction):
        member = self.values[0]
        ticket = load()["tickets"].get(str(interaction.channel_id))
        if not isinstance(member, discord.Member) or not ticket or member.id in (ticket["owner"], interaction.guild.me.id):
            return await interaction.response.send_message("Not possible for this user.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        await interaction.channel.set_permissions(member, overwrite=ALLOW if self.add else None)
        await interaction.followup.send(f"{'Added' if self.add else 'Removed'} {member.mention}", ephemeral=True)


class OptionsButton(ui.Button):
    def __init__(self):
        super().__init__(label="Options", emoji="🔳", custom_id="rz:options")

    async def callback(self, interaction: discord.Interaction):
        if not is_staff(interaction.user):
            return await interaction.response.send_message("Staff only.", ephemeral=True)
        view = ui.View()
        view.add_item(MemberSelect(True))
        view.add_item(MemberSelect(False))
        await interaction.response.send_message("Options:", view=view, ephemeral=True)


async def open_ticket(guild, user, kind):
    """Ysna3 category (ila ma kanetch) w room. Yrajja3 (channel, jdid?)."""
    async with lock:
        data = load()
        for cid, t in list(data["tickets"].items()):
            if t["owner"] == user.id and t["guild"] == guild.id:
                old = guild.get_channel(int(cid))
                if old:
                    return old, False
                del data["tickets"][cid]  # room tmes7et b yed
        role = await staff_role(guild)
        hidden = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            role: ALLOW,
            guild.me: ALLOW,
        }
        cat_name = TYPES[kind][3]
        category = discord.utils.get(guild.categories, name=cat_name)
        if category is None:
            category = await guild.create_category(cat_name, overwrites=hidden)
        number = data["counter"] + 1
        channel = await guild.create_text_channel(
            f"{PREFIX}・{number}", category=category, overwrites={**hidden, user: ALLOW})
        ticket = {"guild": guild.id, "owner": user.id, "kind": kind, "number": number, "claimed": None}
        data["counter"] = number
        data["tickets"][str(channel.id)] = ticket
        save(data)
    await channel.send(view=TicketView(ticket, role.id), file=discord.File(f"assets/{kind}.png"),
                       allowed_mentions=discord.AllowedMentions(users=True, roles=True))
    return channel, True


class TicketSelect(ui.Select):
    def __init__(self):
        options = [discord.SelectOption(label=f"{l} | {a}", value=k, emoji=e)
                   for k, (l, a, e, _) in TYPES.items()]
        options.append(discord.SelectOption(label="Refresh", value="refresh", emoji="🔄"))
        super().__init__(custom_id="rz:type", placeholder="Select from the options", options=options)

    async def callback(self, interaction: discord.Interaction):
        kind = self.values[0]
        if kind == "refresh":
            return await interaction.response.edit_message(view=Panel(interaction.guild_id))
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            channel, new = await open_ticket(interaction.guild, interaction.user, kind)
        except discord.Forbidden:
            return await interaction.followup.send("Bot is missing permissions.", ephemeral=True)
        text = "Your ticket" if new else "You already have a ticket"
        await interaction.followup.send(f"{text}: {channel.mention}", ephemeral=True)


class Panel(ui.LayoutView):
    def __init__(self, guild_id=0):
        super().__init__(timeout=None)
        rules_url = f"https://discord.com/channels/{guild_id}/{RULES_CHANNEL_ID}"
        self.add_item(ui.Container(
            ui.TextDisplay(f"## {logo_emoji} | RZcore Ticket"),
            ui.Separator(),
            ui.TextDisplay("**Welcome!** 👋\n> Please select the type of ticket you want to open from the menu below.\n"
                           "> Make sure to choose the correct category so our team can help you faster."),
            ui.TextDisplay("⚠️ **Before opening a ticket, please make sure to read the ticket rules**\n"
                           "by clicking the button 🎫 **Ticket Rules** before you continue."),
            ui.Separator(),
            ui.MediaGallery(discord.MediaGalleryItem("attachment://panel.png")),
            ui.Separator(),
            ui.ActionRow(TicketSelect()),
            ui.ActionRow(ui.Button(emoji=logo_emoji, url=SERVER_LINK),
                         ui.Button(label="Ticket Rules", emoji="🎫", url=rules_url)),
        ))


async def start_web(port):
    """Render web services need an open port."""
    async def home(request):
        return web.Response(text="RZcore bot online")
    app = web.Application()
    app.router.add_get("/", home)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()


class Bot(commands.Bot):
    async def on_ready(self):
        print(f"Online: {self.user}", flush=True)

    async def setup_hook(self):
        global logo_emoji
        if os.getenv("PORT"):
            await start_web(int(os.environ["PORT"]))
        emoji = discord.utils.get(await self.fetch_application_emojis(), name="rzcore")
        if emoji is None:
            with open("assets/emoji.png", "rb") as f:
                emoji = await self.create_application_emoji(name="rzcore", image=f.read())
        logo_emoji = str(emoji)
        self.add_view(Panel())        # boutons yab9aw ykhedmou ba3d restart
        self.add_view(TicketView())
        await self.tree.sync()


bot = Bot(command_prefix=commands.when_mentioned, intents=discord.Intents.default())


@bot.tree.command(name="panel", description="Send the ticket panel")
@discord.app_commands.default_permissions(administrator=True)
@discord.app_commands.guild_only()
async def panel(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    ch = interaction.channel
    await staff_role(interaction.guild)
    await ch.send(file=discord.File("assets/header.png"))
    await ch.send(view=Panel(interaction.guild_id), file=discord.File("assets/panel.png"))
    await ch.send(file=discord.File("assets/footer.png"))
    await interaction.followup.send("Done ✅", ephemeral=True)


if not TOKEN:
    raise SystemExit("DISCORD_TOKEN is missing")
bot.run(TOKEN)
