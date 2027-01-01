# esp32-board

A small desk display that shows what you need at a glance: the next buses
from a nearby stop, tube line status, National Rail departures, today's and
tomorrow's weather, or a photo from your Immich library. You choose what it shows, and when, on a
settings page in your browser, or with a button on the board.

It's made of two parts:

- **The board:** a Waveshare ESP32-C6-LCD-1.9 (a 1.9" 320×170 colour
  screen with two RGB LEDs) running the firmware in `board/`.
- **The server:** a small web app (`esp32board/`) that runs in Docker on a
  machine on your home network. It fetches the data, works out what the
  board should show, and serves the settings page.

## The displays

| Display | What it shows | LED |
|---|---|---|
| 🚌 **Bus arrivals** | The next bus of each route at your stop: route, destination and minutes until due | Follows one route you pick: red when it's due within 3 min, amber within 5, otherwise green (both thresholds adjustable) |
| 🚇 **Tube status** | 1 line in large text, or 3 lines as cards, each with a status badge. Disruption details scroll when they're too long | Green when the line it follows has a good service, otherwise red |
| 🚆 **Train departures** | A station's next departures (time, destination, platform, expected time), optionally only trains calling at a station you pick. Or choose one platform for a station-style platform indicator: the next train, a scrolling "Calling at" line, the two trains after it and a big clock | Follows the next train: green on time, amber late, red cancelled (or off) |
| 🌤️ **Weather** | Today and tomorrow side by side: icon, high/low, rain chance, wind, morning/afternoon/evening, and a "what to wear" tip (coat, jacket, umbrella…). Today is highlighted until 18:00, then tomorrow. Add a second place (say Porto) and hold BOOT to switch between it and home; the board remembers which | Blue if you'll need an umbrella on the highlighted day, otherwise green (or off) |
| 🌼 **Pollen** | Today's grass, tree and weed pollen: a line for the day ("High grass pollen") and, for each kind, a drawn icon in a ring that fills a quarter per level (low, moderate, high, very high). For the board's location (General); pollen is forecast in Europe, in season (Open-Meteo) | Green when none or low, amber when moderate, red when high (or off) |
| 🔭 **Sky tonight** | For astrophotography. Left: when it's dark tonight, a verdict ("Clear 21:00-02:00", "Cloudy all night"), cloud by the hour through the night, the Moon's phase with when it rises or sets, the low temperature, wind and whether dew is likely. Right: the five best targets you can actually see (the Moon, planets, bright clusters and galaxies, and nebulae for a narrowband filter), by name, brightest first. You choose the directions you can see (N to NW, plus overhead), how high a target must be, what to suggest, when your night ends, and what counts as clear. Night vision draws it in red on black, and it can dim the screen. For the board's location (General); worked out on the server, with clouds from Open-Meteo | Green for a clear stretch of 2 hours or more tonight, amber for a shorter gap, red when cloudy (or off) |
| 🛰️ **ISS passes** | When the International Space Station can be seen from the board's location in the next three days. Left: the next pass (Tonight, Tomorrow or the date, start and end time, how long until it starts or "Now", where it appears and where it goes, how high it gets, roughly how bright, and whether the sky should be clear). Right: the passes after it, each with a green or red dot for clear or cloudy. Only passes in the dark while the station is sunlit count, at least as high as you choose. Clear and night vision follow Sky tonight. Tick it under Schedule and a clear pass turns the screen on from 5 minutes before (between midnight and 6am only if you tick that too). Worked out on the server with PyEphem, from CelesTrak's orbit | Amber in the minutes before a pass, green during it (or off) |
| 🗑️ **Bin day** | When the next collection is ("Tomorrow"), a wheelie bin in each colour going out with its name, and the collection after that. You enter each bin, its colour, how often it's collected and one collection date. To have it show by itself on collection eve, add a **moment** (below) | The colour of the bin going out (or off) |
| ⏳ **Countdown** | Days until the next event in big numbers, with its name and date, and the two after it below. You add as many events as you like on the settings page (a name and a date); tick "Every year" for birthdays and holidays, other events drop off once they've passed | Lights up on the day of an event (or off) |
| ⚽ **Football** | One or two favourite teams (searched by name on the settings page). Each team's next match: the two clubs' logos, the competition, the day and kick-off time, and the last result. While a team is playing, its live score and the minute instead (and the final score for a while after the whistle). With two teams, one row each, the sooner match on top. Hold BOOT while a team is playing (or just after) for the match's stats first (each match in turn when both teams are playing) (possession, shots, shots on target, corners, fouls and cards as bars in the clubs' colours, and who scored), then the league table of each favourite team's league in turn (the whole table in two columns, top half on the left: position, matches played and points, your team in its colour, marks for the European and relegation places), then back to the matches | While playing: green winning, amber drawing, red losing (or off). When anyone scores, both LEDs flash in the scoring club's colour for 10 seconds |
| 🚴 **Cycling** | Road cycling: the men's UCI WorldTour and the World Championships (elite men's time trial and road race). Between races: the next one with a countdown, and the four after it, the biggest in bold. During a stage race: today's stage (start and finish, distance, a little profile for flat, hilly, mountain or time trial), its winner once it's in, and the overall top five with time gaps. On the day of a race and two days after: the top five. When races overlap, the biggest shows and another gets a line. From Wikipedia, so results arrive when its editors add them, usually soon after the finish | The leader's jersey colour during a stage race (or off) |
| 🏎️ **Formula 1** | A little race car in the top corner. The next race weekend: every session in UK time (finished ones greyed, the next one marked) and a big countdown to the next ("in 21h 47m", "Live now"). During a race, the whole running order in two columns (position, team colour, driver) with the lap, updated about every 30 seconds, and the finishing order until the official result is in (ESPN). For two days after a race, its top five with gaps and team colours. After the season's last race: a gold trophy with the drivers' and teams' champions beside the final standings, then, once next season's calendar is out, a countdown to its first race. The championship standings (drivers or teams) on the right | Green while a session is on (or off) |
| 📈 **Investments** | Your Trading 212 account (Invest or Stocks ISA). Left: what it's worth (holdings plus cash), its return in £ and %, today's change, and the cash. Right: the four biggest holdings, each with its return, value and share of the account. Tick "Hide amounts" for percentages only. Needs a read-only Trading 212 API key (see below); not in the BOOT rotation until you tick it | Green when up today, red when down (or off) |
| 💱 **Exchange rate** | One currency in another (GBP to EUR to start with, or any pair of about 30 currencies): today's rate in big type, its change since the working day before in green or red, what 100 buys, and a chart of the last 30 days with the high and low. The European Central Bank's reference rates, published once a working day | Off |
| 🏃 **Running** | Your runs from Garmin Connect (road, trail and treadmill): distance, moving time, average pace (min/km) and number of runs this week (from Monday), this month and this year, in three cards. Needs a Garmin personal API key (see below); not in the BOOT rotation until you tick it | Off |
| ✈️ **Flight** | A flight someone is following, picked on the Flight tab: its status (Scheduled, Boarding, Delayed, In the air, Landed, Cancelled), the route with the plane along it, departure and arrival times (each airport's local time) with any delay, a countdown to take-off or landing, and height and speed in the air. It shows as soon as you pick it and stops by itself an hour after landing; BOOT moves on as usual, and it comes round again at the end of the rotation | Blue in the air, amber delayed, green landed, red cancelled |
| 📜 **This day in history** | Something that happened on today's date: the year in big type, how long ago it was, and what happened. One of the events Wikipedia's editors pick for the day, a different one every few minutes (1, 2, 5 or 15) | Off |
| 📰 **Headlines** | The latest BBC News headlines, one at a time: the headline in the biggest type that fits, a short summary under it, and how long ago it was published. A new one every 1, 2 or 5 minutes; hold BOOT for the next. Pick the section on the settings page: top stories, UK, world, business, technology, science or sport. From the BBC's public news feeds | Off |
| 🧩 **Riddle of the day** | A classic riddle in the biggest type that fits, a new one each day, from over 300; none comes back until the board has shown them all. Hold BOOT for the answer, and hold it again for another riddle | Off |
| ⏰ **Clock** | Two faces. **Digits:** big gradient digits with a blinking colon, the date, and a thin bar filling up over each minute. **Words:** the time in words ("almost half past / one") in serif type, a cheeky line for the time of day ("Kettle on?", "Friday. Finally.", "Big day: Sam" on a countdown event day), and the sun or moon travelling an arc from sunrise to sunset at the board's location. **Weather:** the time and date on the left; on the right today's weather icon (a moon after dark), and the temperature now with the high and low (at the board's location). For a bedroom or the night. 24- or 12-hour, and the screen can be dimmed (full, 50%, 25% or 10%) while it shows. Add a moment (say Clock every day 22:00–07:00) to have it show by itself | Off |
| 🌍 **World clocks** | The time in up to four cities you pick (London, Dubai and Bangalore to start with), one per row in big digits, each with a sun or moon that follows sunrise and sunset there, how far it is from UK time, and "Tomorrow" or "Yesterday" when its date isn't the UK's. 24 or 12-hour. Daylight saving is handled by the server | Off |
| 🖼️ **Photo** | A photo from Immich: "on this day" in past years (or a favourite), a random favourite, or a random photo from an album. Changes every 30 seconds by default | Off |
| 📶 **Wi-Fi code** | A QR code that visitors scan with their phone's camera to join the Wi-Fi the board is on, with no password to type. The board makes it from its own saved details: the password isn't sent to the server, and screenshots leave the code out. Anyone who can see it can join, so it's not in the BOOT rotation until you tick it, auto-rotate skips it, and once you stop on it with BOOT it stays until the next press | Off |

Bus, tube, train, weather, pollen, sky tonight, ISS passes, bin day, countdown, football, cycling, Formula 1, investments, exchange rate, running, history, headlines, riddles, the clock, world clocks and the Wi-Fi code each have a **dark or light** screen, chosen
in that display's settings (by default bus and trains are amber on black,
tube and weather are light).

**Moments:** times when one display takes over the screen, set in the
**Schedule** section of the **General** tab, next to the screen's on-times.
You add your own (Tube status on weekdays 07:00–09:00, Bin
day on Mondays 17:00–22:00), and there are automatic ones: Football on a
favourite team's match day and again at kick-off, Countdown on the day
of an event, and (if you tick them) Formula 1 from 5 minutes before a race
starts and ISS passes from 5 minutes before a pass when the sky should be
clear, both turning the screen on. The rules:

- During a moment, its display shows whenever the screen is on.
- BOOT dismisses it until the screen next comes on, or a new moment starts
  (so on match day you can move on in the morning, and Football is back at
  kick-off).
- When moments overlap, the newest shows first and BOOT steps back through
  the others still on, then to your usual display. When the screen comes on
  with several already on, all-day ones (match day, a birthday) go first.
- Moments follow the screen schedule unless you tick **Turn the screen on**
  (kick-off can turn it on too, and start up to 30 minutes early). Choosing that display again with BOOT
  during the moment keeps the screen on.

**Auto-rotate:** the board can step through the displays in the rotation
by itself while the screen is on, every 5 seconds by default (or 10, 15
or 30 seconds, 1, 2, 5 or 10 minutes), set in **General → Screen**, or
switched on and off by double-clicking BOOT. Notes and moments still come
first: rotation pauses while one shows. Each time the screen comes on it
starts from your usual display; a BOOT press moves on and restarts the
interval there. Displays with nothing set up (no bins, no teams) are
skipped, and the bottom row shows "Next in 4s". Because a single press
waits 0.4 seconds to see whether a second one follows, switching display
with BOOT is a touch slower than before.

**Notes:** anyone the board is shared with can send a short note from the
**Note** tab of its page ("Dinner's in the oven"). It takes over the screen in the
biggest text that fits, with who sent it and when, and the LED blinks pink
until someone presses BOOT (or it's removed on the page, or a day passes).
By default it turns the screen on if it's off; untick that to have it wait
for the screen's next on-time.

Every display but the clock has the same bottom row: the time, a countdown to the next
update, and when data last arrived (the photo display shows when the photo
was taken instead). If the board loses its connection, the middle of that
row turns red: "No Wi-Fi since 20:31" or "Server offline since 20:31".

## Games

Triple-click BOOT to switch the board to its games, and triple-click again
to go back to the displays (it also goes back by itself when the screen
turns off). The screen shows one game at a time with the board's best in
it; press BOOT for the next game, and hold BOOT to play the one showing.
While a game is on, BOOT is that game's button; when it ends you see your
score ("New record!" when it beats the board's best), and BOOT takes you
back to the games. Tick the games you want on the settings page's
**Games** tab, which also shows each best, a small chart of your last 40
scores in each game (so you can see yourself improving), and can reset them.
While you play, your best shows at the top right.

| Game | How it plays | Score |
|---|---|---|
| 🎯 **Reaction** | Wait for the screen to turn green, then press as fast as you can. Five goes, each timed in milliseconds from the moment you press; pressing before green doesn't count and that go is played again | Your average (and your fastest single go) |
| 🧱 **Stack** | A block slides back and forth; press to drop it on the tower. Whatever sticks out past the block below is cut off, and each block slides a little faster. Drop it within a few pixels for a perfect drop: nothing is cut | Blocks placed |
| ⏱️ **Stop the clock** | A timer counts up; stop it at exactly 10.00 seconds. The numbers vanish at 3 seconds, so you count the rest in your head | How far off you were |
| 🎚️ **Sweet spot** | A needle swings across a gauge; press when it's in the green. Each hit makes the green smaller and the needle faster, until you miss | Hits |
| 🥁 **Copy the rhythm** | The circle and LED flash a short beat; tap it back. Each round the rhythm comes back one beat longer, until a tap is off the beat | The longest rhythm copied |
| 🏃 **Jumper** | The runner keeps running; press to jump over what's in the way, which comes faster and faster | Things jumped |
| 🐦 **Flutter** | Tap to flap a little bird up through the gaps between the columns scrolling by; let go and it drops. Touch a column and it's over | Gaps flown through |
| 🎣 **Fishing** | Five casts. When the float dips (and the LED flashes), press within half a second to hook the fish; pressing before that scares it off. Then tap to reel it in, keeping the line's tension in the green: too tight and it snaps, too slack for too long and the fish swims off. Bigger fish are further out and pull harder | Your catch's total weight |
| ⛳ **Mini golf** | Nine holes seen from above. Press to stop the arrow spinning round the ball, then press again to stop the power bar. The ball bounces off the walls and drops in the cup if it isn't going too fast; after eight strokes you pick up | Strokes for the round (fewest wins) |
| 🪨 **Catapult** | Knock the targets off wooden towers. Press to stop the swinging aim, then again for the power. The stone smashes the blocks it hits, pops targets, and whatever's left without support falls (a target that falls two blocks pops too). Three stones a level; clear it for a bonus for each stone left, and the next level is harder | Points |
| ⚽ **Penalty shootout** | A marker sweeps across the goal: press to shoot at it. The keeper dives as you kick, guessing right more often (and reaching further) as you score; outside the posts is wide. Three misses and it's over | Goals scored |
| 🐍 **Snake** | Each press turns the snake a quarter turn to the right. Eat the dots to grow; hitting a wall or yourself ends it. It speeds up as it grows | Dots eaten |
| 🎯 **Darts** | 301 down to exactly zero. A line sweeps across the board: press to fix it, then press again as a second line crosses where you want to throw (the dart lands within a few pixels). Three darts a turn; going below zero is a bust and the turn doesn't count | Darts thrown (fewest wins) |
| 🚀 **Lander** | Hold BOOT to fire the engine, let go to fall. Touch down on the pad slower than the safe speed (it turns green) before the fuel runs out. Each landing scores for the fuel left and how gently you landed; the next starts faster, with stronger gravity and less fuel. One crash and it's over | Points |

## The buttons

| Button | Screen off | Screen on |
|---|---|---|
| **BOOT** (press) | Turns the screen on for 5 minutes | Clears a note if one is showing; otherwise switches to the next display |
| **BOOT** (double-click) | (Turns the screen on) | Auto-rotate on or off |
| **BOOT** (triple-click) | (Turns the screen on) | To the games, or back to the displays. In the games a press is the next game and a hold plays it |
| **BOOT** (hold for a second) | Turns the screen on | Photo: next photo. Clock: next face (the settings page follows). Tube: 1 or 3 lines (the settings page follows too). History: next event. Riddle: the answer, then another riddle. Football: the match's stats while a team is playing, then each favourite team's league table, then the matches (not saved; the matches again next time the screen comes on). Trains with a platform chosen: that platform or the whole station (saved, so the settings page follows) |
| **BOOT** (hold 10 seconds, let go) | Forgets the Wi-Fi and starts setup again (countdown from 3 seconds) | Same |
| **BOOT** (hold 20 seconds) | Resets the board completely: new Wi-Fi, and it's a new board that needs pairing | Same |
| **RST** | Restarts the board; the screen then stays on for 5 minutes | Same |

The BOOT button only rotates through the displays you've ticked "In
rotation" on the settings page. Wherever you stop becomes the display
showing.

## The settings site

Open `http://<server>:8008/` from your phone or computer and sign in with
your email: you get a sign-in link, no password. Each board has its own
settings page, listed under **Your boards**. A board's page has these
tabs:

- **Apps:** a card for each display: whether it's the one showing
  and whether the BOOT button rotates through it (a newly added display
  joins by itself; untick it if you don't want it). Drag a card by the dots
  on its left to change the order the board steps through them, then save.
  **Settings** under a card unfolds that display's settings: bus stop (**Choose on
  map** shows the stops nearby with their routes; pick one) and the LED
  route from that stop's routes,
  tube lines (1 or 3) and LED line, train station (type its name or
  code), an optional "calling at" station and a platform, photo source and how
  often it changes.
- **Games:** which games the board's games screen shows (triple-click BOOT
  to get there), its colours, and the board's best in each, with a reset.
- **Note:** send a note to the screen, or remove the one showing (the tab
  has a pink dot while a note is up).
- **Flight:** follow a flight. Search by the two airports' 3-letter codes
  and day (today or tomorrow) and tap **Follow** on one, or type its flight
  number. Anyone the board is shared with can. **Stop** ends it early.
  While you follow one, the screen stays on from an hour before it leaves
  to an hour after it lands, even outside the schedule or with your phone
  away (but between midnight and 6am it follows those as usual); untick
  **Keep the screen on while following a flight** to stop that.
- **Screenshot:** what the board is showing right now (it takes up to 15
  seconds to arrive).
- **General**, with a second row of tabs. **Screen:** when the screen is
  on (always, or on a schedule; by default weekdays 07:15–08:00), **Phone
  nearby** (below), how long a BOOT press keeps it on, the picture upside
  down (for a board that stands or hangs the other way up) and auto-rotate.
  **Moments:** when a display takes over. **This board:** the
  board's name and location (the town it's in: Weather, Pollen, Sky tonight
  and the clock use it; times stay UK time), and who it's shared with: the owner can add someone's
  email, and the board appears in their list when they sign in. The
  owner can also make someone it's shared with the owner, or remove the
  board.

**Phone nearby:** pair your phone with the board over Bluetooth (General →
Screen → Phone nearby → **Pair a phone**; then, on the phone, Bluetooth settings →
**Desk board XXXX**, where XXXX is the end of the board's ID) and the
screen only comes on when a paired phone is near. No app is needed: the
board stays connected to a paired phone, even locked in a pocket, judges
how close it is from the signal, and the pairing keys never leave the
board. The phone shows it as a connected Bluetooth device: leave it
connected.
Up to three phones, iPhone or Android. Choose how it combines with the
schedule (**Schedule and phone**, the default: on during the schedule
while a phone is near; **Schedule or phone**; **Phone only**), what counts
as near (**At the desk**, **Same room**, **Next room too**: judged from the
signal's strength, so walls and pockets make it rough), and how long
without a phone before the screen goes off (5 minutes by default). Until a
phone is paired, the schedule works on its own; **Forget all phones**
undoes it. Bluetooth only turns on once a phone is paired, as it uses some
of the board's memory.

Changes reach the board within about 15 seconds. Outside the schedule the
screen and LED are off, and the server doesn't call TfL, National Rail,
the weather service, Immich or Trading 212.

To use it from outside your home, publish it through a
[Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/)
(a "Published application" route pointing at `http://<server>:8008`) and
set `PUBLIC_BASE_URL` to that address, so pairing QR codes point there.
Only people who signed in, and only for their own boards, can see or
change anything.

## Getting it running

You'll need the board, a machine that runs Docker on the same network, a
[TfL API key](https://api-portal.tfl.gov.uk/) (free), and for the photo
display an Immich server with an API key.

### 1. The server

Make a folder on the server with three files from this repository:
[`docker-compose.yml`](docker-compose.yml), [`update.sh`](update.sh) and
[`.env.example`](.env.example) saved as `.env`. Fill in `.env`: your TfL
keys, and optionally the public address, Resend details for sign-in
emails and the admin emails. The compose file holds no settings, so it
stays as it is in git.

Then start it, and later update it, with:

```bash
./update.sh
```

It fetches the latest `docker-compose.yml`, pulls the image and restarts
the server if anything changed. Run it again after editing `.env`.

The image runs on ARM (aarch64) machines. Boards, owners and settings are
kept in a SQLite database in `./data`; owners connect their own Immich
server on each board's Photo settings.

To back it up, [`backup.sh`](backup.sh) copies `./data` and `.env` to
another machine over SSH once a day (see
[DEVELOPMENT.md](docs/DEVELOPMENT.md#shipping) for setting it up and
restoring).

### 2. The board

On a Mac with [Homebrew](https://brew.sh), with the board plugged in over
USB:

```bash
brew install arduino-cli
```

```bash
./board.sh setup
```

```bash
cp board/config.example.h board/config.h
```

Edit `board/config.h` and set `SERVER_URL` to `http://<server>:8008`. If
the server is also published on the internet (see "The settings page"),
add its public address as `PUBLIC_SERVER_URL`: the board then uses it
whenever it's away from your home network, and switches back by itself at
home. These are the same for every board; git ignores the file. Then:

```bash
./board.sh flash
```

### 3. First start: Wi-Fi

The firmware has no Wi-Fi details in it. On first start the board makes
its own Wi-Fi hotspot and its screen shows a QR code:

1. Scan the QR code with your phone's camera. It joins the board's
   hotspot (`ESP32-Board-` followed by four characters).
2. A setup page opens by itself (if not, go to `192.168.4.1`). Pick your
   home Wi-Fi and type its password.
3. The board connects, shows "Connected", and restarts.

### 4. Pair it with your account

A new board shows **"Pair this board"** with a QR code and a code such as
`W5Q9-7EVF`. Scan the QR code with your phone (or open `/pair` on the
settings site and type the code), sign in with your email, and tap **Add
this board**. You're its owner. A short first-run page asks for a name,
what it should show, your town for the weather and when the screen is on;
if you have another board (or had one), you can set it up the same way
instead. The code changes every 15 minutes.

The board's General tab also has **Copy settings from another board**
(for a replacement: boards you reset, deleted or gave away are kept for
90 days) and **Email me if this board stops checking in**, on by default.

The Wi-Fi password is stored on the board only. To change network, **hold
BOOT for 10 seconds and let go** (a countdown appears after 3): the board
forgets the Wi-Fi and shows the setup screen again.

### Flight data (AeroDataBox)

The Flight display needs an AeroDataBox key on the server: subscribe to
AeroDataBox's free Basic plan on RapidAPI and put your RapidAPI key in
the server's `.env` as `AERODATABOX` (for a key from API.market or from
AeroDataBox directly, also set `AERODATABOX_VIA=apimarket` or `direct`).
The free plan is small (a few hundred units a month), so the server
spends as little as it can: a search costs 2–4 units and is cached for
30 minutes; a followed flight is checked only while it's on the screen,
every 10 minutes around take-off, landing and in the air and every 30
minutes otherwise (2 units each).

AeroDataBox is sometimes behind, still saying "Boarding" after a flight has
left. Once a flight is due out, the server also looks for its plane in the
live positions from [adsb.lol](https://www.adsb.lol) (free, no key; data
under the [ODbL](https://opendatacommons.org/licenses/odbl/1-0/)). It
only counts a plane of that airline whose recorded path starts at the
departure airport at the right time; if it can't be sure, the board says
when the flight was due out and since when there's been no update.

### Investments (Trading 212)

The Investments display reads your Trading 212 account through its
public API, with a key only the board's owner can enter:

- In Trading 212, open Settings › API and generate a key with **only**
  the Account data and Portfolio permissions, so it can see your account
  but can't place orders or move money. If you can, limit it to your
  server's IP address.
- Paste the key and its secret in the board's Investments settings. An
  older key that came without a secret (the "Authorization" string
  Homepage's Trading 212 widget uses) works on its own: leave the secret
  blank. A key with only the Account data permission (like
  Homepage's) shows the account but not the holdings ("Needs Portfolio
  access"); give it the Portfolio permission too to see them. They
  are checked with Trading 212, stored encrypted, never shown again (only
  the key's last 4 characters), never logged, and sent only to Trading
  212. People the board is shared with can't see or change them.
- Making someone else the owner, or removing the board, deletes them;
  they aren't kept for copying settings to another board either.
- The server asks Trading 212 at most once a minute, and only while the
  display is on the screen. Tick **Hide amounts** if others can see the
  board: it then shows percentages only.
- "Today" is the change in your profit since the first look of the day
  (so deposits, buys and sells don't count); after a server restart it
  starts again from then ("Since 10:42"). It's not financial advice.

### Running (Garmin Connect)

The Running display adds up your runs through Garmin Connect's Personal
API, with a key only the board's owner can enter:

- In Garmin Connect on the web, open Settings › Personal API Key and
  create a key (it's shown once). Paste it in the board's Running
  settings. It's checked with Garmin, stored encrypted, never shown again
  (only its last 4 characters), never logged, and sent only to Garmin.
  The Personal API is read-only.
- Garmin's keys expire (you choose 30 days to a year; Garmin emails a
  week before). When it does, the screen says so: make a new key and
  paste it.
- Making someone else the owner, or removing the board, deletes it; it
  isn't kept for copying settings to another board either.
- The server asks Garmin at most every 15 minutes, and only while the
  display is on the screen.

### Giving a board away

- **To someone you've shared it with:** on its General tab, **Make
  owner**. You stay on as someone it's shared with (remove yourself if
  you like).
- **To anyone else:** **Remove this board** on its General tab. It
  forgets its settings, the people it was shared with and your Immich,
  Trading 212 and Garmin keys,
  and shows a pairing screen. Then hold BOOT for 10 seconds so it forgets
  your Wi-Fi too.
- **A board you got second-hand,** still showing someone else's display:
  **hold BOOT for 20 seconds**. It forgets everything, including its ID,
  and starts again as a new board: set up the Wi-Fi and pair it. Nothing
  of the previous owner's carries over, and if it's online it also
  disappears from the previous owner's list. `./board.sh monitor` shows the
board's log if something isn't working.

## Updates

Boards update themselves over Wi-Fi: a new firmware reaches every board
within a minute or two of being released, and only the first install
needs a USB cable. Updates are signed, and a board that can't reach the server
after an update goes back to the version it had. The board's General
tab shows which firmware it runs.

## Troubleshooting

- **"Can't reach the server"** (at start-up) or **"Server offline since…"**
  (in red at the bottom): check that the container is running
  (`docker compose ps`) and `SERVER_URL` in `board/config.h`. The board
  keeps showing the last data it had and recovers by itself; the LED stays
  off meanwhile.
- **"No Wi-Fi since…"** or **"Can't connect to <network>":** the board
  can't reach your Wi-Fi and keeps retrying. To use a different network,
  hold BOOT for 10 seconds.
- **The screen is dark:** it's probably outside the schedule. Press BOOT,
  or check the General tab.
- **Photo display says Immich isn't connected:** enter your Immich
  address and API key in the board's Photo settings; saving checks them. Use an address the server can reach over the internet: only admins can
  enter one on a private network (such as `192.168.…`), because anyone can
  pair a board here.
- **The board shows "Pair this board" again:** nobody owns it (or the
  server's database was reset). Pair it again from your phone.
- **Sign-in email never arrives:** check spam. Without `RESEND_API_KEY`
  and `EMAIL_FROM` the link is printed in the server log instead
  (`docker compose logs esp32-board`). Each address can ask for 3 links
  per 15 minutes.
- **Something looks wrong on the screen:** open the Screenshot tab to see
  exactly what the board is drawing.

## For developers

How the parts fit together, running and testing locally, deploying, and
adding a display: see [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md). Notes for
AI coding agents are in [AGENTS.md](AGENTS.md).
