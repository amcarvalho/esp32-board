/*
 * ESP32-C6-LCD-1.9 Board: bus arrivals / tube status
 *
 * One firmware with several displays. Every 15 seconds the board calls
 * the backend's GET /display, which returns
 *     {"mode": "bus" | "tube" | "weather", "items": [...],
 *      "led": "green" | "amber" | "red" | "blue" | "off"}
 * and draws whichever display the mode names. Everything configurable
 * (which display, bus stop, which route / line drives the LED, LED
 * thresholds, tube lines) is set on the backend's web form at
 * http://<server>:8008/ and needs no reflash. The server also decides
 * the LED colour; the board just shows it.
 *
 * SCREEN SCHEDULE
 * - The server says whether the screen should be on ("screen": "on" |
 *   "off", from the form's General settings). When off, the backlight
 *   and LED are off and the board just keeps checking in.
 * - A BOOT press while off (or a reboot) wakes the screen for
 *   "wake_minutes"; the bottom row then counts down to switching off.
 *   While woken, the board asks /display?wake=1 to get data anyway.
 *
 * BUTTONS
 * - BOOT (GPIO9): screen off -> wake it. Screen on -> step to the next
 *   display (asks the server, so the form stays in sync). Hold for 0.8s
 *   on the photo display -> next photo (other displays: free for later).
 * - RST: reboots the board (hardware, no code needed); the screen then
 *   shows for the wake time.
 *
 * BUS display (black)
 * - Up to 5 rows: route, destination, minutes until due
 * - Rows slide in when the list of routes/destinations changes
 *
 * TUBE display (light), 1 or 3 lines (set on the form; the board goes by
 * how many lines the server sends)
 * - 3 lines: a card per line: the line name on a block of its TfL colour
 *   (wipes in when the card changes), a status pill (green good / amber
 *   minor / red severe or closed / grey overnight), and disruption
 *   details that scroll when they don't fit
 * - 1 line: one big card with the name and pill on top and the disruption
 *   details below in large wrapped text, scrolling up smoothly in a loop
 *   if it doesn't fit
 *
 * WEATHER display (light)
 * - Today and tomorrow side by side: drawn icon, high/low, summary, rain
 *   chance and wind, morning/afternoon/evening icons and temperatures,
 *   and a "what to wear" pill
 * - The day that matters now (today, or tomorrow in the evening) has a
 *   blue outline; the place name is in the bottom row
 *
 * PHOTO display (black)
 * - A photo from the user's Immich library, already cropped to 320x155
 *   and converted to RGB565 by the server; streamed and drawn row by row
 *   (so it barely uses memory). Downloaded only when the photo changes.
 * - Bottom row: date taken, "N years ago", clock.
 *
 * The other displays share this bottom row:
 *     Left: current London time HH:MM:SS
 *     Center: countdown to next fetch
 *     Right: last successful fetch HH:MM:SS
 *
 * OFFLINE NOTICE
 * - After 2 failed check-ins in a row the bottom row says, in red, "No
 *   Wi-Fi since 20:31" or "Server offline since 20:31" (when data last
 *   arrived), the LED turns off (its colour would be stale) and each
 *   check-in tries once instead of three times, so the BOOT button stays
 *   responsive. The first good check-in clears it.
 *
 * LIVE PREVIEW
 * - Everything is drawn into a full-screen buffer in memory (gfx, a
 *   320x170 canvas) and pushed to the display with showScreen(). The small
 *   scrolling-text areas draw straight to the display for smoothness and
 *   are copied into the buffer too. When the server's reply says
 *   "screenshot": true, the board uploads the buffer to POST /preview.
 *
 * Text uses proportional Helvetica fonts from U8g2 (smooth at size,
 * unlike the scaled-up 5x7 built-in font).
 *
 * SERVER ADDRESSES
 * - SERVER_URL in config.h is the server on the home network. Optionally
 *   PUBLIC_SERVER_URL is the same server's public (HTTPS) address, e.g.
 *   through a Cloudflare Tunnel. Only the part before the path is used.
 * - On start-up the board tries home first, then public. When the one in
 *   use stops answering (OFFLINE_AFTER failed check-ins) it tries the
 *   other; while on public it re-checks home every 10 minutes.
 * - HTTPS is verified against the ESP32 core's built-in CA bundle.
 * - Every request says which one is in use (header X-Board-Via).
 *
 * BOARD API (phase 2)
 * - The board registers its ID and secret (POST /api/board/register) and
 *   sends both with every request (X-Board-Id, Authorization: Bearer).
 *   If the server answers 401 it registers again.
 * - A board without an owner gets "mode": "pair" with a pairing code and
 *   address: it shows a QR code and the code until someone claims it.
 *
 * FIRST BOOT (provisioning.ino)
 * - Every board runs the same firmware. On first boot it creates its own
 *   ID and secret, then opens a setup hotspot and shows a QR code that
 *   joins it; a setup page on the phone asks for the home Wi-Fi, which is
 *   stored on the board only. Hold BOOT for 10 seconds and let go to
 *   forget the Wi-Fi and set up again; hold it for 20 seconds to reset
 *   the board completely (new ID: a new board to the server, needing
 *   pairing). (Holding BOOT while powering on
 *   enters the chip's flashing mode instead, so that can't be used.)
 *
 * config.h (git-ignored): SERVER_URL, optional PUBLIC_SERVER_URL (both
 * #defines or const char*). Flash with ./board.sh flash.
 */

#include <U8g2lib.h>  // fonts; must come before Arduino_GFX_Library.h
#include <Arduino_GFX_Library.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <Adafruit_NeoPixel.h>
#include <time.h>
#include <vector>
#include <Preferences.h>
#include <WebServer.h>
#include <DNSServer.h>
#include <esp_random.h>
#include "qrcode.h"   // ESP-IDF's QR code generator (ships with the core)
#include <algorithm>
#include <Update.h>
#include <esp_ota_ops.h>
#include <esp_timer.h>
#include "config.h"   // SERVER_URL, optional PUBLIC_SERVER_URL (git-ignored)
#include "ota_key.h"  // public key that firmware updates must be signed with
#if __has_include("version.h")
#include "version.h"  // FW_VERSION, written by board.sh (git-ignored)
#endif
#ifndef FW_VERSION
#define FW_VERSION "0.0.0-dev"
#endif

// ================= PINS =================
#define TFT_CS    7
#define TFT_DC    6
#define TFT_RST   14
#define TFT_MOSI  4
#define TFT_SCLK  5
#define TFT_BL    15  // backlight (LCD_BL on the Waveshare schematic)
// The backlight is active-low on this board: LOW = on, HIGH = off.
#define BL_ON     LOW
#define BL_OFF    HIGH
#define BL_PWM_HZ 20000  // dimming (the clock): PWM, above hearing

#define LED_PIN   3
#define LED_COUNT 2

#define BUTTON_PIN 9  // BOOT button, active low

// ================= DISPLAY ==============
Arduino_DataBus *bus = new Arduino_HWSPI(TFT_DC, TFT_CS, TFT_SCLK, TFT_MOSI);
Arduino_GFX *tft = new Arduino_ST7789(bus, TFT_RST, 1, false, 170, 320, 35, 0, 35, 0);
// Everything is drawn here first, then pushed to the display by show().
// Keeping the whole screen in memory is what makes screenshots possible.
Arduino_Canvas *gfx = new Arduino_Canvas(320, 170, tft);

// ================= LED ==================
Adafruit_NeoPixel strip(LED_COUNT, LED_PIN, NEO_RGB + NEO_KHZ800);

// ================= FONTS ================
#define FONT_SMALL    u8g2_font_helvR08_tf   // bottom row, disruption text (_tf: has the middle dot)
#define FONT_PILL     u8g2_font_helvB10_tr   // tube status pill
#define FONT_PILL_SM  u8g2_font_helvB08_tr
#define FONT_TITLE    u8g2_font_helvB10_tf   // titles with a middle dot (F1)
#define FONT_ROW      u8g2_font_helvB12_tr   // bus destination, messages
#define FONT_BIG      u8g2_font_helvB14_tr   // bus route & due, tube line name
#define FONT_HUGE     u8g2_font_helvB18_tr   // single tube line name
#define FONT_MED      u8g2_font_helvR10_tr   // weather summary
// _tf fonts include the degree sign.
#define FONT_TEMP     u8g2_font_helvB24_tf   // weather high
#define FONT_TEMP_LOW u8g2_font_helvB12_tf   // weather low
#define FONT_PART     u8g2_font_helvB10_tf   // weather morning/afternoon/evening
// Notes: the biggest that fits; _tf for accents (the server sends Latin-1 only).
#define FONT_NOTE_L   u8g2_font_helvB18_tf
#define FONT_NOTE_M   u8g2_font_helvB14_tf
#define FONT_NOTE_S   u8g2_font_helvB12_tf
#define FONT_NOTE_XS  u8g2_font_helvB10_tf
#define FONT_COUNT    u8g2_font_logisoso42_tn  // countdown days (digits only)
#define FONT_CLOCK    u8g2_font_logisoso92_tn  // the clock (digits and colon only)
#define FONT_CLOCK_SM u8g2_font_logisoso78_tn  // the clock when 12-hour time is too wide
#define FONT_W_QUIP   u8g2_font_lubB12_tr      // words clock: the line for the time of day
#define FONT_W_PHRASE u8g2_font_lubI19_tr      // "almost half past"
#define FONT_W_PHR_SM u8g2_font_lubI14_tr
#define FONT_W_HOUR   u8g2_font_osb41_tr       // "one", then smaller if it doesn't fit
#define FONT_W_HOUR2  u8g2_font_osb35_tr
#define FONT_W_HOUR3  u8g2_font_osb29_tr
#define FONT_X_TIME   u8g2_font_logisoso58_tn  // weather clock: the time
#define FONT_X_TEMP   u8g2_font_fur30_tf       // weather clock: the temperature now
const char *DEG = "\xC2\xB0";               // UTF-8 degree sign

// ================= SHARED LAYOUT ========
const int SCREEN_WIDTH = 320;
const int BOTTOM_ROW_Y = 155;
const int BOTTOM_ROW_HEIGHT = 15;

const unsigned long REFRESH_MS = 15000;

// ================= COLOURS ==============
const uint16_t BLACK  = 0x0000;
const uint16_t WHITE  = 0xFFFF;
const uint16_t RED    = 0xF800;
const uint16_t ORANGE = 0xFD20;
const uint16_t CYAN   = 0x07FF;
const uint16_t YELLOW = 0xFFE0;
// Tube display palette.
uint16_t COL_CARD, COL_SHADOW, COL_TEXT, COL_DIM, COL_GOOD, COL_MINOR, COL_SEVERE, COL_CLOSED, COL_FOOTER;
// Each display is dark or light (the server's "theme"); applyTheme() in
// drawing.ino fills these palettes for the one showing.
bool darkTheme = true;
// Bus, train and note palette.
uint16_t B_BG, B_TEXT, B_ROUTE, B_DUE, B_LINE, B_DIM, B_LATE, B_CANCEL;
uint16_t INK;  // dark text on light colours (line blocks, amber pills): the same in both themes
// Weather display palette.
uint16_t W_BG, W_CARD, W_SHADOW, W_TEXT, W_FOCUS, W_DIM, W_HIGH, W_LOW, W_RAIN, W_LINE,
         W_CLOUD, W_CLOUD_DARK, W_SNOW;

// ================= STATE ================
enum Mode { MODE_NONE, MODE_BUS, MODE_TUBE, MODE_TRAIN, MODE_WEATHER, MODE_AIR, MODE_SKY, MODE_ISS, MODE_BINS, MODE_COUNTDOWN, MODE_FOOTBALL, MODE_CYCLING, MODE_F1, MODE_INVEST, MODE_RUNNING, MODE_FLIGHT, MODE_HISTORY, MODE_RIDDLE, MODE_GAME, MODE_CLOCK, MODE_PHOTO, MODE_PAIR, MODE_NOTE, MODE_UNKNOWN };
Mode currentMode = MODE_NONE;
String unknownModeName;
// ---- identity and Wi-Fi (provisioning.ino) ----
String boardId;          // 8 characters, e.g. K7M29QX4 (shown as K7M2-9QX4)
String boardSecret;      // 64 hex characters, never shown
String wifiSsid, wifiPass;
const unsigned long WIFI_RESET_COUNTDOWN_MS = 3000;  // countdown appears
const unsigned long WIFI_RESET_HOLD_MS = 10000;      // let go after this: Wi-Fi forgotten
const unsigned long FACTORY_RESET_HOLD_MS = 20000;   // held this long: new board (new ID)

// ---- registration and pairing ----
bool registered = false;   // the server knows this board's ID and secret
int lastHttpCode = 0;
const char *resetReason = "unknown";  // why the board last started, sent in X-Board-Health
String pairKey;            // pairing screen drawn for this code + address

// ---- firmware updates (ota.ino) ----
const uint64_t OTA_CONFIRM_MS = 5ULL * 60ULL * 1000ULL;  // a new update must check in by then
const int OTA_MAX_TRIES = 3;     // failed downloads before giving up on a version
bool otaPending = false;         // running a new update that hasn't checked in yet
String otaFailed;                // version that couldn't be installed or started
String otaTriedVersion;          // version being tried, and how often (RAM only)
int otaTries = 0;
esp_timer_handle_t otaTimer = nullptr;
extern "C" bool verifyRollbackLater();  // overridden in ota.ino

// ---- server addresses ----
String homeRoot;           // e.g. http://192.168.1.78:8008
String publicRoot;         // e.g. https://board.example.com ("" if not set)
String serverRoot;         // the one in use
bool usingPublic = false;
unsigned long lastHomeCheck = 0;
const unsigned long HOME_RECHECK_MS = 10UL * 60UL * 1000UL;
time_t lastFetchTime = 0;
bool haveData = false;

// ---- offline notice ----
int failedFetches = 0;         // check-ins in a row that failed
const int OFFLINE_AFTER = 2;   // ~30s: one blip doesn't count
bool offlineNoWifi = false;    // Wi-Fi down (vs. server not answering)
time_t firstFailureAt = 0;
unsigned long nextFetchAt = 0;
unsigned long lastScrollAt = 0;
long lastSecondShown = -1;

// ---- bus ----
struct BusRow {
  String route;
  String dest;
  int due;
};
const int MAX_BUSES = 5;
BusRow previousBuses[MAX_BUSES];
int previousBusCount = 0;

// ---- tube ----
// Declared up here so Arduino's generated prototypes can see them.
enum Level { GOOD, MINOR, SEVERE, CLOSED };
struct Rgb { uint8_t r, g, b; };

struct LineRow {
  String name;
  String colour;
  String headline;
  String reason;
  int severity;
};
const int MAX_LINES  = 3;
const int CARD_X     = 4;
const int CARD_W     = SCREEN_WIDTH - 2 * CARD_X;
const int CARD_H     = 46;
const int CARD_GAP   = 4;
const int CARD_TOP   = 2;
const int BLOCK_W    = 112;                       // line-colour block with the name
const int RIGHT_X    = CARD_X + BLOCK_W + 8;      // status area to its right
const int RIGHT_W    = CARD_X + CARD_W - 6 - RIGHT_X;
const int REASON_W   = RIGHT_W;
const int REASON_H   = 11;  // FONT_SMALL incl. descenders
const int REASON_DY  = 32;  // reason strip offset within a card
const unsigned long SCROLL_MS = 35;
const int SCROLL_GAP = 48;

LineRow lines[MAX_LINES];
int lineCount = 0;
Arduino_Canvas *reasonCanvas[MAX_LINES];  // off-screen strips: no flicker
int scrollOffset[MAX_LINES];
int reasonWidth[MAX_LINES];

// ---- tube, single line ----
const int S_X = 4, S_Y = 2, S_W = SCREEN_WIDTH - 8, S_H = 148;
const int S_BAND_H = 50;    // top band: colour block + pill
const int S_BLOCK_W = 176;  // colour block with the line name
const int S_TEXT_X = S_X + 12;
const int S_TEXT_Y = S_Y + S_BAND_H + 7;
const int S_TEXT_W = S_W - 24;
const int S_TEXT_H = S_Y + S_H - 5 - S_TEXT_Y;
int tubeLayout = 0;             // 1 or 3 as currently drawn; 0 = nothing yet
String singleKey;               // last single-line item drawn
std::vector<String> singleText; // wrapped disruption text
bool singleIsNote = false;      // "No reported disruption" etc.
bool singleScrolls = false;     // text taller than the area
int singleOffset = 0;           // scroll position in pixels
unsigned long singleScrollAt = 0;
unsigned long singlePauseUntil = 0;
Arduino_Canvas *singleCanvas = nullptr;  // off-screen text area: no flicker
#define FONT_REASON u8g2_font_helvR18_tr
const int S_LINE_H = 23;                 // line height for FONT_REASON
const unsigned long S_SCROLL_MS = 40;    // one pixel per tick
const unsigned long S_PAUSE_MS = 2500;   // pause at the start of each loop
const int S_SCROLL_GAP = 30;             // space before the text repeats

// ---- train ----
const int MAX_TRAINS = 5;
bool trainPlatformLayout = false;   // one platform's indicator, not the station's board
String trainTitle;                  // station name
String trainPlatform;
String callingText;                 // platform layout: where the next train calls
int callingWidth = 0;
int callingOffset = 0;              // scroll position in pixels
unsigned long callingScrollAt = 0;
const int CALL_X = 4, CALL_Y = 34, CALL_W = SCREEN_WIDTH - 8, CALL_H = 18;
const unsigned long CALL_SCROLL_MS = 30;  // one pixel per tick
const int CALL_GAP = 60;                  // space before the text repeats
Arduino_Canvas *callingCanvas = nullptr;  // off-screen strip: no flicker

// ---- bins ----
String binsKey;                 // what's on screen, to redraw only on change

// ---- countdown ----
String countdownKey;            // what's on screen, to redraw only on change

// ---- football ----
String footballKey;             // what's on screen, to redraw only on change
bool footballTable = false;     // a league table is showing (holding BOOT: the next one)
bool footballStats = false;     // a match's stats are showing (holding BOOT: the league table)
bool footballLive = false;      // a match on the screen is on or just finished (holding BOOT: its stats)

// ---- history ----
String historyKey;              // what's on screen, to redraw only on change

// ---- cycling ----
String cyclingKey;              // what's on screen, to redraw only on change

// ---- F1 ----
String f1Key;                   // what's on screen, to redraw only on change

// ---- games (game.ino; one file per game: game_*.ino) ----
// A triple-click switches to the games (the server answers mode "game");
// the screen shows the game picked, BOOT the next one, holding BOOT plays.
// Off: no game on. Start: BOOT still held from starting it. Play: the game
// runs (its own tick and press). Wait/Go/Pause: the reaction game's stages.
// Done: the result.
enum GameState { GAME_OFF, GAME_START, GAME_PLAY, GAME_WAIT, GAME_GO, GAME_PAUSE, GAME_DONE };
enum GameKind { GK_REACTION, GK_STACK, GK_CLOCK, GK_SWEET, GK_RHYTHM, GK_JUMPER, GK_COUNT };
GameState gameState = GAME_OFF;
GameKind gameKind = GK_REACTION;
const int GAME_MAX_ROUNDS = 10;
int gameRounds = 5;             // reaction goes, from the server
int gameBest = 0;               // the board's best in the game showing (-1: none)
bool gameLower = true;          // a lower score is better (reaction, clock)
String gameName = "Reaction";
int gameIndex = 0, gameCount = 1;   // "2 / 6"
String gameKey;                 // idle screen drawn for this

// ---- riddle ----
String riddleKey;               // what's on screen, to redraw only on change
bool riddleRevealed = false;    // the answer is showing (holding BOOT then: another riddle)

// ---- clock ----
String clockKey;                // the minute on screen, to redraw only on change
int clockHours = 24;            // 24 or 12
bool clockDate = true;          // the date under the time
bool clockWords = false;        // the words face (else digits)
String clockQuip;               // words face: a line for the time of day
int sunriseMin = -1, sunsetMin = -1;  // words face: minutes after midnight (-1: unknown)
const uint16_t ICON_SUN  = 0xFD60;  // weather icons: deep yellow, visible on light grey
const uint16_t ICON_DROP = 0x2C7D;  // blue
bool clockWeather = false;      // the weather face
String wxKey;                   // weather face: today's weather as sent ("" = none)
int wxNow, wxHigh, wxLow, wxRain;
bool wxHasNow, wxNight;
String wxIcon, wxSummary;
int backlightPct = 100;         // backlight brightness, 0-100
bool backlightPwm = false;      // the backlight pin is on PWM (else plain on/off)

// ---- note ----
String noteKey;                 // note on screen ("" = none yet)
// ---- football goal ----
unsigned long goalUntil = 0;    // LEDs flash the scorer's colour until then
uint32_t goalColour = 0;
String ledName;                 // the LED colour the server last asked for
const unsigned long GOAL_FLASH_MS = 10000;
const unsigned long GOAL_BLINK_MS = 150;

bool ledFlash = false;          // a note: the LED blinks
bool ledFlashOn = false;
unsigned long ledFlashAt = 0;
const unsigned long LED_FLASH_MS = 600;

// ---- photo ----
String photoId;       // photo on screen ("" = none yet)
String photoTaken;    // e.g. "30 Nov 2019"
String photoAgo;      // e.g. "7 years ago"
uint16_t photoRow[320];

// ---- weather ----
String weatherKey;    // last items drawn, to redraw only on change
String weatherTitle;  // place name, shown in the bottom row (weather and air)
String weatherOther;  // the other weather place (holding BOOT switches to it); "" if none

// ---- sky tonight ----
String skyKey;        // what's on screen, to redraw only on change
bool skyRed = false;  // night vision: red on black (Sky tonight and ISS passes)
String issKey;        // ISS passes on screen
String investKey;     // Investments on screen
String runningKey;    // Running on screen
String flightKey;     // Flight on screen
const int K_CARD_Y = 3, K_CARD_H = 148, K_CARD_W = 154, K_PAD = 7;  // their two cards
uint16_t K_BG, K_CARD, K_SHADOW, K_TEXT, K_DIM, K_LINE, K_GOOD, K_WARN, K_BAD, K_CLOUD, K_MOON;

// ---- air quality ----
String airKey;        // what's on screen, to redraw only on change

// ---- screen schedule ----
bool screenOn = true;         // backlight state
bool scheduledOn = true;      // what the server's schedule says
unsigned long wakeUntil = 0;  // millis() until which a button wake lasts
int wakeMinutes = 5;          // from the server

bool awake() { return (long)(wakeUntil - millis()) > 0; }

// ---- button ----
bool buttonDown = false;
unsigned long buttonChangedAt = 0;
bool longPressDone = false;            // the current hold already acted
bool wifiCountdownShown = false;       // "keep holding to set up new Wi-Fi"
const unsigned long LONG_PRESS_MS = 800;
// A press waits this long for a second one (a double-click) before acting.
const unsigned long DOUBLE_CLICK_MS = 400;
bool clickPending = false;             // a short press, waiting to see if a second follows
unsigned long clickAt = 0;             // when it was let go
bool secondClick = false;              // the press now down is a double-click's second
bool doublePending = false;            // a double-click, waiting to see if a third press follows
bool thirdClick = false;               // the press now down is a triple-click's third

// ---- auto-rotate ----
bool rotating = false;                 // the server is rotating the displays
unsigned long rotateAt = 0;            // millis() of the next switch

// Push the full-screen buffer to the display.
void showScreen() { gfx->flush(); }

// Defined in tube.ino. Arduino doesn't generate prototypes for functions
// returning std::vector, so declare it here for the other sketch files.
std::vector<String> wrapText(Arduino_GFX *g, const String &text, int maxW);

bool isOffline() { return failedFetches >= OFFLINE_AFTER; }

// "No Wi-Fi since 20:31" / "Server offline since 20:31": when data last
// arrived (or when it first failed, if it never did).
String offlineText() {
  time_t since = lastFetchTime ? lastFetchTime : firstFailureAt;
  struct tm t;
  localtime_r(&since, &t);
  char buf[40];
  snprintf(buf, sizeof(buf), "%s since %02d:%02d",
           offlineNoWifi ? "No Wi-Fi" : "Server offline", t.tm_hour, t.tm_min);
  return String(buf);
}

// =====================================================================
//                            TEXT HELPERS
// =====================================================================
int textWidth(Arduino_GFX *g, const String &s) {
  int16_t x1, y1;
  uint16_t w, h;
  // With wrapping on, the library caps the measured width at the canvas
  // width, so long text looks like it fits. Never wrap here.
  g->setTextWrap(false);
  g->getTextBounds(s, 0, 0, &x1, &y1, &w, &h);
  return w;
}

// Height of a capital letter in the current font, for vertical centring.
int capHeight(Arduino_GFX *g) {
  int16_t x1, y1;
  uint16_t w, h;
  g->getTextBounds("H", 0, 0, &x1, &y1, &w, &h);
  return h;
}

// Draw s with its capitals vertically centred in [top, top + height).
void drawTextCentredY(Arduino_GFX *g, const uint8_t *font, const String &s,
                      int x, int top, int height, uint16_t colour) {
  g->setFont(font);
  g->setTextSize(1);
  g->setTextColor(colour);
  g->setCursor(x, top + (height + capHeight(g)) / 2);
  g->print(s);
}

// What a display was last drawn from: these fields of the reply, as JSON,
// one after another. (ArduinoJson 7's serializeJson() replaces a String's
// content rather than adding to it, so each goes through its own String.)
String jsonKey(JsonObject doc, std::initializer_list<const char *> fields) {
  String key, part;
  for (const char *f : fields) {
    serializeJson(doc[f], part);
    key += part;
    key += '\x1f';
  }
  return key;
}

// s shortened with "..." so it fits in maxW pixels (current font).
String fitText(Arduino_GFX *g, const String &s, int maxW) {
  if (textWidth(g, s) <= maxW) return s;
  String t = s;
  while (t.length() > 1 && textWidth(g, t + "...") > maxW) t.remove(t.length() - 1);
  t.trim();
  return t + "...";
}

// Message in the middle of the screen (above the bottom row).
void showMessage(const String &msg, uint16_t colour) {
  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, screenBg());
  gfx->setFont(FONT_ROW);
  gfx->setTextSize(1);
  String m = fitText(gfx, msg, SCREEN_WIDTH - 20);
  drawTextCentredY(gfx, FONT_ROW, m, (SCREEN_WIDTH - textWidth(gfx, m)) / 2, 0, BOTTOM_ROW_Y, colour);
  showScreen();
}

// =====================================================================
//                               SETUP
// =====================================================================
void setup() {
  Serial.begin(115200);

  strip.begin();
  strip.setBrightness(50);
  strip.fill(strip.Color(0, 255, 0));
  strip.show();

  pinMode(BUTTON_PIN, INPUT_PULLUP);

  backlightPwm = ledcAttach(TFT_BL, BL_PWM_HZ, 8);
  if (!backlightPwm) pinMode(TFT_BL, OUTPUT);  // no dimming, just on/off
  setBacklight(100);

  if (!gfx->begin()) {
    Serial.println("Not enough memory for the screen buffer");
  }
  tft->invertDisplay(true);
  gfx->setUTF8Print(true);  // TfL text can contain non-ASCII; unknown glyphs are skipped
  gfx->setTextWrap(false);  // we wrap text ourselves
  gfx->fillScreen(BLACK);

  INK = gfx->color565(20, 22, 28);
  applyTheme(false);  // light: the setup and pairing screens are white

  for (int i = 0; i < MAX_LINES; i++) {
    int y = CARD_TOP + i * (CARD_H + CARD_GAP) + REASON_DY;
    reasonCanvas[i] = new Arduino_Canvas(REASON_W, REASON_H, tft, RIGHT_X, y);
    reasonCanvas[i]->begin(GFX_SKIP_OUTPUT_BEGIN);
    reasonCanvas[i]->setUTF8Print(true);
    scrollOffset[i] = 0;
    reasonWidth[i] = 0;
  }
  singleCanvas = new Arduino_Canvas(S_TEXT_W, S_TEXT_H, tft, S_TEXT_X, S_TEXT_Y);
  singleCanvas->begin(GFX_SKIP_OUTPUT_BEGIN);
  singleCanvas->setUTF8Print(true);
  callingCanvas = new Arduino_Canvas(CALL_W, CALL_H, tft, CALL_X, CALL_Y);
  callingCanvas->begin(GFX_SKIP_OUTPUT_BEGIN);
  callingCanvas->setUTF8Print(true);
  Serial.printf("Memory after screen buffers: %u bytes free, largest block %u\n",
                ESP.getFreeHeap(), ESP.getMaxAllocHeap());

  homeRoot = rootOf(SERVER_URL);
#ifdef PUBLIC_SERVER_URL
  publicRoot = rootOf(PUBLIC_SERVER_URL);
#endif
  serverRoot = homeRoot;

  resetReason = resetReasonText();
  otaStart();           // before Wi-Fi, which can wait forever
  WiFi.mode(WIFI_STA);  // radio on first: the ID is made from real randomness
  loadIdentity();
  Serial.printf("Board ID: %s\n", formattedId().c_str());
  if (!loadWifi()) runSetupPortal();  // first boot: never returns
  connectSavedWifi();

  showMessage("Wi-Fi connected", ORANGE);
  Serial.println("\nWiFi Connected!");
  Serial.print("IP: ");
  Serial.println(WiFi.localIP());
  delay(800);
  chooseServer();
  registerBoard();  // retried by fetchAndDisplay() if the server isn't there yet

  configTime(0, 0, "pool.ntp.org", "time.nist.gov");
  setenv("TZ", "Europe/London", 1);
  tzset();

  // After a (re)boot the screen shows for the wake time, so you can see
  // it came back even outside the schedule.
  wakeUntil = millis() + (unsigned long)wakeMinutes * 60000UL;

  gfx->fillScreen(BLACK);
  fetchAndDisplay();
}

// =====================================================================
//                               LOOP
// =====================================================================
void loop() {
  unsigned long now = millis();

  if (gameState != GAME_OFF) {  // a game on: nothing else until it ends
    gameLoop(now);
    delay(1);  // lets Wi-Fi and the idle task run; BOOT is read every ~1 ms
    return;
  }

  checkButton(now);

  // On the public address: every 10 minutes, see if home is reachable again.
  if (usingPublic && now - lastHomeCheck >= HOME_RECHECK_MS) {
    lastHomeCheck = now;
    if (serverAnswers(homeRoot)) useServer(false, "home network is back");
  }

  if ((long)(now - nextFetchAt) >= 0) {
    fetchAndDisplay();
    now = millis();
  }

  // A button wake ran out outside the schedule: switch off now rather
  // than at the next fetch.
  if (screenOn && !scheduledOn && !awake()) screenOff();

  if (!screenOn) {
    delay(20);
    return;
  }

  long remaining = (long)(nextFetchAt - now) / 1000 + 1;
  if (remaining != lastSecondShown) {
    lastSecondShown = remaining;
    drawBottomRow((int)remaining);
  }

  if (currentMode == MODE_TUBE && tubeLayout == 3 && now - lastScrollAt >= SCROLL_MS) {
    lastScrollAt = now;
    for (int i = 0; i < lineCount; i++) drawReason(i, true);
  }
  if (currentMode == MODE_TUBE && tubeLayout == 1 && singleScrolls &&
      (long)(now - singlePauseUntil) >= 0 && now - singleScrollAt >= S_SCROLL_MS) {
    singleScrollAt = now;
    int cycle = (int)singleText.size() * S_LINE_H + S_SCROLL_GAP;
    singleOffset = (singleOffset + 1) % cycle;
    if (singleOffset == 0) singlePauseUntil = now + S_PAUSE_MS;
    drawSingleText();
  }
  if (goalUntil) {  // a goal: fast flashes in the scorer's colour, then the usual LED
    if ((long)(now - goalUntil) >= 0) {
      goalUntil = 0;
      String back = ledName;
      ledName = "";
      setLED(back);
    } else {
      strip.fill(((now / GOAL_BLINK_MS) % 2) ? goalColour : strip.Color(0, 0, 0));
      strip.show();
    }
  }
  if (ledFlash && now - ledFlashAt >= LED_FLASH_MS) {
    ledFlashAt = now;
    ledFlashOn = !ledFlashOn;
    strip.fill(ledFlashOn ? strip.Color(255, 0, 170) : strip.Color(0, 0, 0));
    strip.show();
  }
  if (currentMode == MODE_TRAIN && trainPlatformLayout && now - callingScrollAt >= CALL_SCROLL_MS) {
    callingScrollAt = now;
    drawCalling(true);
  }

  delay(5);
}

// BOOT button. A short press acts on release; a hold acts as soon as it
// reaches LONG_PRESS_MS (no need to guess when to let go). Changes within
// 30ms of the last one are switch bounce.
void checkButton(unsigned long now) {
  bool down = digitalRead(BUTTON_PIN) == LOW;
  if (down != buttonDown && now - buttonChangedAt >= 30) {
    unsigned long held = now - buttonChangedAt;
    buttonDown = down;
    buttonChangedAt = now;
    if (down) {
      longPressDone = false;
      // Down again soon after a short press: the second of a double-click;
      // soon after a double-click: the third of a triple-click.
      thirdClick = doublePending && now - clickAt < DOUBLE_CLICK_MS;
      doublePending = false;
      secondClick = !thirdClick && clickPending && now - clickAt < DOUBLE_CLICK_MS;
      clickPending = false;
    } else if (!longPressDone && held < LONG_PRESS_MS) {
      if (thirdClick) {
        thirdClick = false;
        tripleClick(now);
      } else if (secondClick) {
        secondClick = false;
        doublePending = true;  // acts in DOUBLE_CLICK_MS unless a third press comes
        clickAt = now;
      } else if (!screenOn) {
        shortPress(now);  // waking: no need to wait for a second press
      } else {
        clickPending = true;  // acts in DOUBLE_CLICK_MS unless another press comes
        clickAt = now;
      }
    } else if (wifiCountdownShown) {
      wifiHoldReleased(held);  // 10-20 s: set up new Wi-Fi
    }
    return;
  }
  if (clickPending && !buttonDown && now - clickAt >= DOUBLE_CLICK_MS) {
    clickPending = false;
    shortPress(now);  // no second press came: a single press
  }
  if (doublePending && !buttonDown && now - clickAt >= DOUBLE_CLICK_MS) {
    doublePending = false;
    doubleClick(now);  // no third press came: a double-click
  }
  if (buttonDown && !longPressDone && now - buttonChangedAt >= LONG_PRESS_MS) {
    longPressDone = true;
    secondClick = thirdClick = false;  // a hold, not a double- or triple-click
    longPress(now);
  }
  // Still holding: from 3 s a countdown; let go after 10 s to set up new
  // Wi-Fi, or keep holding to 20 s to reset the board completely.
  if (buttonDown && screenOn) {
    if (checkWifiResetHold(now - buttonChangedAt)) wifiCountdownShown = true;
  } else if (wifiCountdownShown) {
    wifiCountdownShown = false;
    lastSecondShown = -1;  // let go early: normal bottom row again
  }
}

// Short press: wake the screen, or step to the next display.
void shortPress(unsigned long now) {
  if (!screenOn) {
    wake();
    return;
  }
  // Outside the schedule, any press also restarts the wake time.
  if (!scheduledOn) wakeUntil = now + (unsigned long)wakeMinutes * 60000UL;
  nextDisplay();
}

// Triple-click (screen on): to the games, or back to the displays. The
// server keeps which (and goes back by itself when the screen turns off).
void tripleClick(unsigned long now) {
  if (!screenOn) return;
  if (!scheduledOn) wakeUntil = now + (unsigned long)wakeMinutes * 60000UL;
  Serial.println("Button: triple-click, games");
  drawBottomStatus(currentMode == MODE_GAME ? "Back to the displays..." : "Games...");
  String ignored;
  if (!httpRequest(serverRoot + "/api/board/games", true, ignored)) {
    drawBottomStatus("Couldn't reach the server");
    delay(1500);
  }
  fetchAndDisplay();
  lastSecondShown = -1;
}

// Double-click (screen on): auto-rotate on or off. The server saves it.
// Not in the games (they don't rotate).
void doubleClick(unsigned long now) {
  if (!screenOn || currentMode == MODE_GAME) return;
  if (!scheduledOn) wakeUntil = now + (unsigned long)wakeMinutes * 60000UL;
  Serial.println("Button: double-click, auto-rotate");
  String payload;
  if (!httpRequest(serverRoot + "/api/board/rotate", true, payload)) {
    drawBottomStatus("Couldn't reach the server");
    delay(1500);
  } else {
    JsonDocument doc;
    deserializeJson(doc, payload);
    int every = doc["every"] | 0;
    String msg = "Auto-rotate off";
    if (doc["rotate"] | false)
      msg = "Auto-rotate on: every " + (every < 60 ? String(every) + " s" : String(every / 60) + " min");
    drawBottomStatus(msg);
    delay(1500);
  }
  fetchAndDisplay();
  lastSecondShown = -1;
}

// Hold: wake the screen; on the photo display the next photo, on the clock
// the next face, on tube 1 or 3 lines, on history the next event, on football the league tables
// in turn, on weather the other place, on trains the platform or the
// whole station (the server does it; trains without a platform: nothing).
void longPress(unsigned long now) {
  if (!screenOn) {
    wake();
    return;
  }
  if (currentMode == MODE_GAME) {  // played on the board: no server needed
    if (!scheduledOn) wakeUntil = now + (unsigned long)wakeMinutes * 60000UL;
    startGame();
    return;
  }
  const char *mode, *status;
  String other = weatherOther + "...";
  if (currentMode == MODE_PHOTO) { mode = "photo"; status = "Next photo..."; }
  else if (currentMode == MODE_CLOCK) { mode = "clock"; status = "Next clock face..."; }
  else if (currentMode == MODE_TUBE) { mode = "tube"; status = tubeLayout == 1 ? "3 lines..." : "1 line..."; }
  else if (currentMode == MODE_HISTORY) { mode = "history"; status = "Next event..."; }
  else if (currentMode == MODE_FOOTBALL) {
    mode = "football";
    status = footballTable ? "Next table..." : (footballLive && !footballStats) ? "Match stats..." : "League table...";
  }
  else if (currentMode == MODE_RIDDLE) { mode = "riddle"; status = riddleRevealed ? "Another riddle..." : "The answer..."; }
  else if (currentMode == MODE_WEATHER && weatherOther.length()) { mode = "weather"; status = other.c_str(); }
  else if (currentMode == MODE_TRAIN && trainPlatform.length()) { mode = "train"; status = trainPlatformLayout ? "Whole station..." : "Your platform..."; }
  else return;  // nothing to do on the other displays
  if (!scheduledOn) wakeUntil = now + (unsigned long)wakeMinutes * 60000UL;
  Serial.print("Button: hold on ");
  Serial.println(mode);
  drawBottomStatus(status);
  String ignored;
  // stats=1: this firmware can show a match's stats (football).
  if (!httpRequest(serverRoot + "/api/board/hold?mode=" + mode + "&stats=1", true, ignored)) {
    drawBottomStatus("Couldn't reach the server");
    delay(1500);
  }
  fetchAndDisplay();
  lastSecondShown = -1;
}

void wake() {
  Serial.println("Button: wake");
  wakeUntil = millis() + (unsigned long)wakeMinutes * 60000UL;
  fetchAndDisplay();  // asks with ?wake=1 and turns the screen on
}

void screenOff() {
  Serial.println("Screen off");
  setBacklight(0);
  tft->displayOff();  // panel to sleep too
  strip.fill(strip.Color(0, 0, 0));
  strip.show();
  screenOn = false;
}

void screenOnNow() {
  Serial.println("Screen on");
  currentMode = MODE_NONE;  // forces a full redraw below
  tft->displayOn();
  gfx->fillScreen(BLACK);
  showScreen();
  setBacklight(100);  // the clock dims it once drawn
  screenOn = true;
  lastSecondShown = -1;
}
