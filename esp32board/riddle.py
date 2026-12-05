"""Riddle of the day: a classic riddle (the same for everyone each day),
its answer hidden until BOOT is held on the display; holding again moves
on to another riddle. No outside calls: the riddles are below.

State (one gunicorn worker): per board, today's skips and whether the
answer is showing."""

import random

from . import clock

RIDDLES = [
    ("What has keys but can't open a single lock?", "A piano"),
    ("What gets wetter the more it dries?", "A towel"),
    ("What has a neck but no head?", "A bottle"),
    ("What can you catch but never throw?", "A cold"),
    ("What has hands but can't clap?", "A clock"),
    ("What has one eye but can't see?", "A needle"),
    ("What goes up but never comes down?", "Your age"),
    ("The more you take, the more you leave behind. What are they?", "Footsteps"),
    ("What has a head and a tail but no body?", "A coin"),
    ("What can travel all around the world while staying in one corner?", "A stamp"),
    ("What is full of holes but still holds water?", "A sponge"),
    ("What belongs to you, but other people use it more than you do?", "Your name"),
    ("What has many teeth but can't bite?", "A comb"),
    ("What runs but never walks, has a mouth but never talks?", "A river"),
    ("What can fill a room but takes up no space?", "Light"),
    ("What has to be broken before you can use it?", "An egg"),
    ("I'm tall when I'm young and short when I'm old. What am I?", "A candle"),
    ("What month of the year has 28 days?", "All of them"),
    ("What is always in front of you but can't be seen?", "The future"),
    ("What can you keep after giving it to someone?", "Your word"),
    ("What goes through cities and fields but never moves?", "A road"),
    ("What has a thumb and four fingers but isn't alive?", "A glove"),
    ("What can you hear but never see or touch?", "Your voice"),
    ("What has a bottom at the top?", "Your legs"),
    ("What kind of band never plays music?", "A rubber band"),
    ("What building has the most storeys?", "A library"),
    ("If you drop me I'm sure to crack, but smile at me and I'll smile back. What am I?", "A mirror"),
    ("What comes down but never goes up?", "Rain"),
    ("What has four wheels and flies?", "A rubbish lorry"),
    ("What has a ring but no finger?", "A telephone"),
    ("What can you hold in your left hand but not in your right?", "Your right elbow"),
    ("What has lots of eyes but can't see?", "A potato"),
    ("What starts with T, ends with T, and has T in it?", "A teapot"),
    ("Where does today come before yesterday?", "In the dictionary"),
    ("What gets bigger the more you take away from it?", "A hole"),
    ("What is so fragile that saying its name breaks it?", "Silence"),
    ("What has legs but doesn't walk?", "A table"),
    ("What has one head, one foot and four legs?", "A bed"),
    ("What goes up when the rain comes down?", "An umbrella"),
    ("What has a spine but no bones?", "A book"),
    ("What is black when it's clean and white when it's dirty?", "A blackboard"),
    ("What invention lets you look right through a wall?", "A window"),
    ("What tastes better than it smells?", "Your tongue"),
    ("What word is spelled wrong in every dictionary?", "Wrong"),
    ("What can you break even if you never pick it up or touch it?", "A promise"),
    ("What has an eye but sees nothing, and is always moving?", "A storm"),
    ("What is cut on a table but never eaten?", "A pack of cards"),
    ("What has many keys but opens no doors, and a space but no room?", "A keyboard"),
    ("Forward I'm heavy, backward I'm not. What am I?", "A ton"),
    ("What room has no doors and no windows?", "A mushroom"),
    ("What do you throw out when you want to use it, and take in when you don't?", "An anchor"),
    ("What is easy to get into but hard to get out of?", "Trouble"),
    ("What can be measured but has no length, width or height?", "Temperature"),
    ("What has cities but no houses, forests but no trees, and water but no fish?", "A map"),
    ("What flies without wings and cries without eyes?", "A cloud"),
    ("What do you bury when it's alive and dig up when it's dead?", "A plant"),
    ("What is always coming but never arrives?", "Tomorrow"),
    ("What can be cracked, made, told and played?", "A joke"),
    ("What gets sharper the more you use it?", "Your brain"),
    ("What goes all the way round the garden without moving?", "A fence"),
]

_STATE = {}  # board id -> {"day": date ordinal, "skips": n, "answer": bool}


def _board(board_id, now):
    st = _STATE.setdefault(board_id, {"day": 0, "skips": 0, "answer": False})
    if st["day"] != now.date().toordinal():
        st.update(day=now.date().toordinal(), skips=0, answer=False)  # a new day: a new riddle
    return st


def hold(board_id, now=None):
    """Holding BOOT: the answer; holding again, another riddle."""
    st = _board(board_id, now or clock.local_now())
    if st["answer"]:
        st.update(skips=st["skips"] + 1, answer=False)
    else:
        st["answer"] = True


def get_riddle(board_id, now=None):
    """{"items": [{"text", "answer" (once revealed)}], "title", "hint"}."""
    now = now or clock.local_now()
    st = _board(board_id, now)
    order = list(range(len(RIDDLES)))
    random.Random(now.year).shuffle(order)  # a different riddle each day, none twice in a row
    q, a = RIDDLES[order[(now.timetuple().tm_yday - 1 + st["skips"]) % len(order)]]
    item = {"text": q}
    if st["answer"]:
        item["answer"] = a
    hint = "Hold BOOT for another riddle" if st["answer"] else "Hold BOOT for the answer"
    return {"items": [item], "title": "Riddle of the day", "hint": hint}
