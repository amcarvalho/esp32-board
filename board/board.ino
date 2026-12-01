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
 * secrets.h: WIFI_SSID, WIFI_PASSWORD, SERVER_URL. The display URL is
 * SERVER_URL with "/buses" replaced by "/display", unless secrets.h
 * defines DISPLAY_URL. Flash with ./board.sh flash.
 */

#include <U8g2lib.h>  // fonts; must come before Arduino_GFX_Library.h
#include <Arduino_GFX_Library.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <Adafruit_NeoPixel.h>
#include <time.h>
#include <vector>
#include "secrets.h"  // WIFI_SSID, WIFI_PASSWORD, SERVER_URL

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
#define FONT_ROW      u8g2_font_helvB12_tr   // bus destination, messages
#define FONT_BIG      u8g2_font_helvB14_tr   // bus route & due, tube line name
#define FONT_HUGE     u8g2_font_helvB18_tr   // single tube line name
#define FONT_MED      u8g2_font_helvR10_tr   // weather summary
// _tf fonts include the degree sign.
#define FONT_TEMP     u8g2_font_helvB24_tf   // weather high
#define FONT_TEMP_LOW u8g2_font_helvB12_tf   // weather low
#define FONT_PART     u8g2_font_helvB10_tf   // weather morning/afternoon/evening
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
// Tube display palette (light theme).
uint16_t COL_CARD, COL_SHADOW, COL_TEXT, COL_DIM, COL_GOOD, COL_MINOR, COL_SEVERE, COL_CLOSED, COL_FOOTER;
// Weather display palette (light theme, like the tube display).
uint16_t W_BG, W_CARD, W_SHADOW, W_TEXT, W_FOCUS, W_DIM, W_HIGH, W_LOW, W_RAIN, W_LINE,
         W_CLOUD, W_CLOUD_DARK, W_SNOW;

// ================= STATE ================
enum Mode { MODE_NONE, MODE_BUS, MODE_TUBE, MODE_WEATHER, MODE_PHOTO, MODE_UNKNOWN };
Mode currentMode = MODE_NONE;
String unknownModeName;
String displayUrl;
String nextModeUrl;
String serverRoot;  // e.g. http://host:8008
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

// ---- photo ----
String photoId;       // photo on screen ("" = none yet)
String photoTaken;    // e.g. "30 Nov 2019"
String photoAgo;      // e.g. "7 years ago"
uint16_t photoRow[320];

// ---- weather ----
String weatherKey;    // last items drawn, to redraw only on change
String weatherTitle;  // place name, shown in the bottom row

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
const unsigned long LONG_PRESS_MS = 800;

// Push the full-screen buffer to the display.
void showScreen() { gfx->flush(); }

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

  pinMode(TFT_BL, OUTPUT);
  digitalWrite(TFT_BL, BL_ON);

  if (!gfx->begin()) {
    Serial.println("Not enough memory for the screen buffer");
  }
  tft->invertDisplay(true);
  gfx->setUTF8Print(true);  // TfL text can contain non-ASCII; unknown glyphs are skipped
  gfx->setTextWrap(false);  // we wrap text ourselves
  gfx->fillScreen(BLACK);

  COL_CARD   = gfx->color565(238, 241, 245);
  COL_SHADOW = gfx->color565(205, 210, 218);
  COL_TEXT   = gfx->color565(20, 22, 28);
  COL_DIM    = gfx->color565(105, 111, 122);
  COL_GOOD   = gfx->color565(0, 150, 60);
  COL_MINOR  = gfx->color565(245, 160, 0);
  COL_SEVERE = gfx->color565(210, 30, 30);
  COL_CLOSED = gfx->color565(120, 120, 120);
  COL_FOOTER = gfx->color565(70, 75, 85);

  W_BG         = WHITE;
  W_CARD       = gfx->color565(238, 241, 245);
  W_SHADOW     = gfx->color565(205, 210, 218);
  W_TEXT       = gfx->color565(20, 22, 28);
  W_FOCUS      = gfx->color565(0, 120, 230);
  W_DIM        = gfx->color565(105, 111, 122);
  W_HIGH       = gfx->color565(225, 105, 15);
  W_LOW        = gfx->color565(25, 110, 215);
  W_RAIN       = gfx->color565(20, 110, 220);
  W_LINE       = gfx->color565(214, 219, 227);
  W_CLOUD      = gfx->color565(168, 177, 191);
  W_CLOUD_DARK = gfx->color565(105, 113, 126);
  W_SNOW       = gfx->color565(110, 165, 230);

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
  Serial.printf("Memory after screen buffers: %u bytes free, largest block %u\n",
                ESP.getFreeHeap(), ESP.getMaxAllocHeap());

#ifdef DISPLAY_URL
  displayUrl = DISPLAY_URL;
#else
  displayUrl = SERVER_URL;
  displayUrl.replace("/buses", "/display");
#endif
  nextModeUrl = displayUrl;
  nextModeUrl.replace("/display", "/mode/next");
  serverRoot = displayUrl.substring(0, displayUrl.lastIndexOf('/'));

  showMessage("Connecting to Wi-Fi...", ORANGE);

  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
  }

  showMessage("Wi-Fi connected", ORANGE);
  Serial.println("\nWiFi Connected!");
  Serial.print("IP: ");
  Serial.println(WiFi.localIP());
  Serial.print("Display URL path: ");
  Serial.println(displayUrl.substring(displayUrl.lastIndexOf('/')));
  delay(800);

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

  checkButton(now);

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
    } else if (!longPressDone && held < LONG_PRESS_MS) {
      shortPress(now);
    }
    return;
  }
  if (buttonDown && !longPressDone && now - buttonChangedAt >= LONG_PRESS_MS) {
    longPressDone = true;
    longPress(now);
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

// Hold: wake the screen, or on the photo display skip to the next photo.
void longPress(unsigned long now) {
  if (!screenOn) {
    wake();
    return;
  }
  if (currentMode != MODE_PHOTO) return;  // free for other displays later
  if (!scheduledOn) wakeUntil = now + (unsigned long)wakeMinutes * 60000UL;
  Serial.println("Button: next photo");
  drawBottomStatus("Next photo...");
  String ignored;
  if (!httpRequest(serverRoot + "/photo/next", true, ignored)) {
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
  digitalWrite(TFT_BL, BL_OFF);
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
  digitalWrite(TFT_BL, BL_ON);
  screenOn = true;
  lastSecondShown = -1;
}

// =====================================================================
//                               NETWORK
// =====================================================================
bool httpRequest(const String &url, bool post, String &payload) {
  // Offline: one quick attempt, so the loop (and BOOT) stays responsive.
  const int maxRetries = isOffline() ? 1 : 3;
  for (int attempt = 1; attempt <= maxRetries; attempt++) {
    if (WiFi.status() != WL_CONNECTED) {
      WiFi.reconnect();
      delay(500);
    }

    HTTPClient http;
    http.setTimeout(5000);
    http.begin(url);
    int code = post ? http.POST("") : http.GET();
    if (code == HTTP_CODE_OK) {
      payload = http.getString();
      http.end();
      return true;
    }
    http.end();
    delay(300);
  }
  return false;
}

void nextDisplay() {
  Serial.println("Button: next display");
  drawBottomStatus("Switching display...");
  String ignored;
  if (!httpRequest(nextModeUrl, true, ignored)) {
    drawBottomStatus("Couldn't reach the server");
    delay(1500);
  }
  fetchAndDisplay();
  lastSecondShown = -1;
}

void fetchAndDisplay() {
  nextFetchAt = millis() + REFRESH_MS;

  String payload;
  String url = awake() ? displayUrl + "?wake=1" : displayUrl;
  if (!httpRequest(url, false, payload)) {
    // Keep the last good screen; the bottom row says it's out of date.
    noteFailure();
    if (!haveData && screenOn) showMessage("Can't reach the server", RED);
    return;
  }

  JsonDocument doc;
  if (deserializeJson(doc, payload)) {
    noteFailure();
    if (!haveData && screenOn) showMessage("Unexpected reply from server", RED);
    return;
  }
  if (isOffline()) {
    Serial.println("Back online");
    lastSecondShown = -1;  // bottom row back to normal
  }
  failedFetches = 0;

  wakeMinutes = doc["wake_minutes"] | wakeMinutes;
  scheduledOn = String(doc["screen"] | "on") == "on";
  bool wantScreenshot = doc["screenshot"] | false;
  if (!scheduledOn && !awake()) {
    if (screenOn) screenOff();
    if (wantScreenshot) uploadScreenshot();  // what it last showed
    return;
  }
  if (!screenOn) screenOnNow();

  if (!doc["items"].is<JsonArray>()) {
    if (!haveData) showMessage("Unexpected reply from server", RED);
    return;
  }

  String modeName = doc["mode"] | "bus";
  Mode mode = MODE_UNKNOWN;
  if (modeName == "bus") mode = MODE_BUS;
  else if (modeName == "tube") mode = MODE_TUBE;
  else if (modeName == "weather") mode = MODE_WEATHER;
  else if (modeName == "photo") mode = MODE_PHOTO;

  bool switched = mode != currentMode || (mode == MODE_UNKNOWN && modeName != unknownModeName);
  if (switched) {
    Serial.print("Mode: ");
    Serial.println(modeName);
    currentMode = mode;
    unknownModeName = modeName;
    gfx->fillScreen(screenBg());
    lastSecondShown = -1;  // redraw the bottom row in the new colours
    previousBusCount = 0;
    lineCount = 0;
    tubeLayout = 0;
    singleKey = "";
    weatherKey = "";
    photoId = "";
  }

  JsonArray items = doc["items"].as<JsonArray>();
  if (mode == MODE_TUBE) showTube(items);
  else if (mode == MODE_BUS) showBuses(items, switched);
  else if (mode == MODE_WEATHER) showWeather(items, doc["title"] | "");
  else if (mode == MODE_PHOTO) showPhoto(items);
  else if (switched) showMessage("\"" + modeName + "\" needs a firmware update", ORANGE);

  setLED(doc["led"] | "");
  showScreen();

  haveData = true;
  lastFetchTime = time(nullptr);
  if (wantScreenshot) uploadScreenshot();
}

// A check-in failed. After OFFLINE_AFTER in a row: offline notice in the
// bottom row and LED off (its colour would be stale).
void noteFailure() {
  if (failedFetches == 0) firstFailureAt = time(nullptr);
  failedFetches++;
  offlineNoWifi = WiFi.status() != WL_CONNECTED;
  if (failedFetches == OFFLINE_AFTER) {
    Serial.println(offlineText());
    setLED("off");
  }
  if (isOffline()) lastSecondShown = -1;  // redraw the bottom row now
}

// The server decides the colour; see the LED settings on the web form.
void setLED(const String &name) {
  uint32_t colour;
  if (name == "green")      colour = strip.Color(0, 255, 0);
  else if (name == "amber") colour = strip.Color(255, 165, 0);
  else if (name == "red")   colour = strip.Color(255, 0, 0);
  else if (name == "blue")  colour = strip.Color(0, 90, 255);
  else if (name == "off")   colour = strip.Color(0, 0, 0);
  else return;  // unknown: leave as is
  strip.fill(colour);
  strip.show();
}

// =====================================================================
//                               BUS
// =====================================================================
const int BUS_TOP = 4;
const int BUS_ROW_H = 30;

void showBuses(JsonArray items, bool forceAnimate) {
  int count = min(MAX_BUSES, (int)items.size());
  BusRow current[MAX_BUSES];
  for (int i = 0; i < count; i++) {
    JsonObject b = items[i];
    current[i].route = b["route"].as<String>();
    current[i].dest  = b["destination"].as<String>();
    current[i].due   = b["due_in_minutes"] | 0;
  }

  // Animate only when routes/destinations change, not just minutes.
  bool hasChanges = forceAnimate || count != previousBusCount;
  for (int i = 0; i < count && !hasChanges; i++) {
    if (current[i].route != previousBuses[i].route ||
        current[i].dest  != previousBuses[i].dest) {
      hasChanges = true;
    }
  }

  previousBusCount = count;
  for (int i = 0; i < count; i++) previousBuses[i] = current[i];

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, BLACK);
  if (count == 0) {
    showMessage("No buses due", ORANGE);
    return;
  }

  int y = BUS_TOP;
  for (int i = 0; i < count; i++) {
    if (hasChanges) {
      for (int xOffset = -40; xOffset <= 0; xOffset += 8) {
        gfx->fillRect(0, y, SCREEN_WIDTH, BUS_ROW_H - 2, BLACK);
        drawBusRow(current[i], y, xOffset);
        showScreen();
        delay(4);
      }
    } else {
      drawBusRow(current[i], y, 0);
    }

    if (i < count - 1) {
      gfx->drawFastHLine(0, y + BUS_ROW_H - 1, SCREEN_WIDTH, 0x39E7);
    }
    y += BUS_ROW_H;
  }
}

void drawBusRow(const BusRow &row, int y, int xOffset) {
  const int h = BUS_ROW_H - 2;

  drawTextCentredY(gfx, FONT_BIG, row.route, 6 + xOffset, y, h, CYAN);

  String dueText = (row.due == 0) ? "Due" : String(row.due) + " min";
  gfx->setFont(FONT_BIG);
  int dueW = textWidth(gfx, dueText);
  int dueX = SCREEN_WIDTH - 8 - dueW;
  drawTextCentredY(gfx, FONT_BIG, dueText, dueX + xOffset, y, h, YELLOW);

  const int destX = 62;
  gfx->setFont(FONT_ROW);
  String dest = fitText(gfx, row.dest, dueX - 10 - destX);
  drawTextCentredY(gfx, FONT_ROW, dest, destX + xOffset, y, h, ORANGE);
}

// =====================================================================
//                               TUBE
// =====================================================================
// TfL statusSeverity: 10 Good Service, 18 No Step Free Access,
// 19 Information, 20 Service Closed. 9 Minor Delays, 7 Reduced Service,
// 8 Bus Service, 11-15/17 partial issues. 0-6 and 16 are severe
// (closures, suspensions, severe delays, not running).
Level levelFor(int severity) {
  if (severity == 10 || severity == 18 || severity == 19) return GOOD;
  if (severity == 20) return CLOSED;
  if (severity < 0) return MINOR;  // unknown
  if (severity <= 6 || severity == 16) return SEVERE;
  return MINOR;
}

uint16_t levelColour(Level level) {
  switch (level) {
    case GOOD:   return COL_GOOD;
    case SEVERE: return COL_SEVERE;
    case CLOSED: return COL_CLOSED;
    default:     return COL_MINOR;
  }
}

// "#0098D4" -> {0, 152, 212}; anything else -> grey. The server sends
// each line's TfL colour, so new lines need no firmware change.
Rgb parseColour(const String &hex) {
  if (hex.length() == 7 && hex[0] == '#') {
    long v = strtol(hex.c_str() + 1, nullptr, 16);
    return {(uint8_t)(v >> 16), (uint8_t)(v >> 8), (uint8_t)v};
  }
  return {105, 111, 122};
}

// Mix c towards target by amount/255.
Rgb mix(Rgb c, Rgb target, uint8_t amount) {
  return {
    (uint8_t)(c.r + ((int)target.r - c.r) * amount / 255),
    (uint8_t)(c.g + ((int)target.g - c.g) * amount / 255),
    (uint8_t)(c.b + ((int)target.b - c.b) * amount / 255),
  };
}

// Light line colours (Circle, Waterloo & City, ...) get dark text.
bool isLight(Rgb c) {
  return (c.r * 299 + c.g * 587 + c.b * 114) / 1000 > 170;
}

void showTube(JsonArray items) {
  int count = min(MAX_LINES, (int)items.size());
  int layout = (count == 1) ? 1 : 3;
  if (layout != tubeLayout) {
    gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, screenBg());
    lineCount = 0;
    singleKey = "";
    tubeLayout = layout;
  }
  if (layout == 1) {
    showTubeSingle(items[0].as<JsonObject>());
    return;
  }
  for (int i = 0; i < count; i++) {
    JsonObject l = items[i];
    String name     = l["line"] | "?";
    String colour   = l["colour"] | "";
    String headline = l["headline"] | (l["status"] | "Unknown");
    String reason   = l["reason"] | "";
    int severity    = l["severity"].isNull() ? -1 : l["severity"].as<int>();

    bool changed = i >= lineCount || lines[i].name != name || lines[i].colour != colour ||
                   lines[i].headline != headline || lines[i].reason != reason ||
                   lines[i].severity != severity;
    lines[i] = {name, colour, headline, reason, severity};
    if (changed) {
      scrollOffset[i] = 0;
      drawCard(i);
    }
  }

  for (int i = count; i < lineCount; i++) {
    int y = CARD_TOP + i * (CARD_H + CARD_GAP);
    gfx->fillRect(CARD_X, y, CARD_W, CARD_H + 2, screenBg());
  }
  lineCount = count;
  if (count == 0) showMessage("No tube lines chosen", COL_DIM);
}

// A card is a line-colour block with the line name (like TfL signage)
// and, to its right, a status pill with the disruption details below.
void drawCard(int i) {
  const LineRow &row = lines[i];
  int y = CARD_TOP + i * (CARD_H + CARD_GAP);
  Rgb base = parseColour(row.colour);
  Level level = levelFor(row.severity);

  // Card with a soft 1px shadow underneath.
  gfx->fillRect(CARD_X, y, CARD_W, CARD_H + 2, screenBg());
  gfx->fillRoundRect(CARD_X, y + 1, CARD_W, CARD_H, 7, COL_SHADOW);
  gfx->fillRoundRect(CARD_X, y, CARD_W, CARD_H, 7, COL_CARD);

  // Colour block wipes in from the left.
  for (int w = 14; ; w += 14) {
    if (w > BLOCK_W) w = BLOCK_W;
    drawBlock(CARD_X, y, w, CARD_H, base);
    showScreen();
    if (w == BLOCK_W) break;
  }

  // Line name centred in the block; smaller font if it doesn't fit.
  const uint8_t *nameFont = FONT_BIG;
  gfx->setFont(nameFont);
  if (textWidth(gfx, row.name) > BLOCK_W - 10) {
    nameFont = FONT_PILL;
    gfx->setFont(nameFont);
  }
  String name = fitText(gfx, row.name, BLOCK_W - 10);
  int nameX = CARD_X + (BLOCK_W - textWidth(gfx, name)) / 2;
  drawTextCentredY(gfx, nameFont, name, nameX, y, CARD_H, isLight(base) ? COL_TEXT : WHITE);

  // Status pill: a dot then the headline; smaller font if it won't fit.
  uint16_t pillColour = levelColour(level);
  uint16_t onPill = (level == MINOR) ? COL_TEXT : WHITE;
  const uint8_t *pillFont = FONT_PILL;
  gfx->setFont(pillFont);
  if (textWidth(gfx, row.headline) + 30 > RIGHT_W) {
    pillFont = FONT_PILL_SM;
    gfx->setFont(pillFont);
  }
  String headline = fitText(gfx, row.headline, RIGHT_W - 30);
  const int pillH = 22;
  int pillW = textWidth(gfx, headline) + 30;
  int pillY = y + 5;
  gfx->fillRoundRect(RIGHT_X, pillY, pillW, pillH, pillH / 2, pillColour);
  gfx->fillCircle(RIGHT_X + 11, pillY + pillH / 2, 3, onPill);
  drawTextCentredY(gfx, pillFont, headline, RIGHT_X + 20, pillY, pillH, onPill);

  // Measure the reason once; drawReason scrolls it if it's too wide.
  reasonCanvas[i]->setFont(FONT_SMALL);
  reasonCanvas[i]->setTextSize(1);
  reasonWidth[i] = textWidth(reasonCanvas[i], reasonText(row));
  drawReason(i, false);
}

// Left part of a card, w pixels wide, rounded on the left only: a
// vertical gradient from a lighter tint at the top to a slightly deeper
// shade at the bottom.
void drawBlock(int x, int y, int w, int h, Rgb base) {
  Rgb top = mix(base, {255, 255, 255}, 70);
  Rgb bottom = mix(base, {0, 0, 0}, 40);
  const int r = 7;
  for (int row = 0; row < h; row++) {
    Rgb c = (row < h / 2)
      ? mix(top, base, row * 255 / (h / 2))
      : mix(base, bottom, (row - h / 2) * 255 / (h - h / 2));
    // Inset for the rounded left corners.
    int inset = 0;
    int dy = (row < r) ? r - 1 - row : (row >= h - r ? row - (h - r) : -1);
    if (dy >= 0) {
      while (inset < r && (r - 1 - inset) * (r - 1 - inset) + dy * dy > (r - 1) * (r - 1)) inset++;
    }
    if (w - inset > 0) {
      gfx->drawFastHLine(x + inset, y + row, w - inset, gfx->color565(c.r, c.g, c.b));
    }
  }
}

// ---------- single-line layout ----------

// Word-wrap text into lines that fit maxW pixels in the current font.
std::vector<String> wrapText(Arduino_GFX *g, const String &text, int maxW) {
  std::vector<String> out;
  String line;
  int i = 0, n = text.length();
  while (i < n) {
    while (i < n && text[i] == ' ') i++;
    int j = i;
    while (j < n && text[j] != ' ') j++;
    if (j == i) break;
    String word = text.substring(i, j);
    i = j;
    String trial = line.length() ? line + " " + word : word;
    if (textWidth(g, trial) <= maxW) {
      line = trial;
      continue;
    }
    if (line.length()) out.push_back(line);
    // A single word wider than the line: cut it.
    while (textWidth(g, word) > maxW && word.length() > 1) {
      int k = word.length() - 1;
      while (k > 1 && textWidth(g, word.substring(0, k)) > maxW) k--;
      out.push_back(word.substring(0, k));
      word = word.substring(k);
    }
    line = word;
  }
  if (line.length()) out.push_back(line);
  return out;
}

void showTubeSingle(JsonObject l) {
  String key;
  serializeJson(l, key);
  if (key == singleKey) return;  // unchanged: keep the current page
  singleKey = key;

  String name     = l["line"] | "?";
  String headline = l["headline"] | (l["status"] | "Unknown");
  String reason   = l["reason"] | "";
  int severity    = l["severity"].isNull() ? -1 : l["severity"].as<int>();
  Rgb base = parseColour(l["colour"] | "");
  Level level = levelFor(severity);

  // Card with shadow.
  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, screenBg());
  gfx->fillRoundRect(S_X, S_Y + 1, S_W, S_H, 9, COL_SHADOW);
  gfx->fillRoundRect(S_X, S_Y, S_W, S_H, 9, COL_CARD);

  // Colour block wipes in, then the line name, large.
  for (int w = 22; ; w += 22) {
    if (w > S_BLOCK_W) w = S_BLOCK_W;
    drawBlock(S_X, S_Y, w, S_BAND_H, base);
    showScreen();
    if (w == S_BLOCK_W) break;
  }
  const uint8_t *nameFont = FONT_HUGE;
  gfx->setFont(nameFont);
  if (textWidth(gfx, name) > S_BLOCK_W - 14) { nameFont = FONT_BIG; gfx->setFont(nameFont); }
  name = fitText(gfx, name, S_BLOCK_W - 14);
  drawTextCentredY(gfx, nameFont, name, S_X + (S_BLOCK_W - textWidth(gfx, name)) / 2,
                   S_Y, S_BAND_H, isLight(base) ? COL_TEXT : WHITE);

  // Status pill, centred in the space right of the block.
  int areaX = S_X + S_BLOCK_W + 8, areaW = S_X + S_W - 8 - areaX;
  const uint8_t *pillFont = FONT_PILL;
  gfx->setFont(pillFont);
  if (textWidth(gfx, headline) + 30 > areaW) { pillFont = FONT_PILL_SM; gfx->setFont(pillFont); }
  headline = fitText(gfx, headline, areaW - 30);
  const int pillH = 26;
  int pillW = textWidth(gfx, headline) + 30;
  int pillX = areaX + (areaW - pillW) / 2, pillY = S_Y + (S_BAND_H - pillH) / 2;
  uint16_t onPill = (level == MINOR) ? COL_TEXT : WHITE;
  gfx->fillRoundRect(pillX, pillY, pillW, pillH, pillH / 2, levelColour(level));
  gfx->fillCircle(pillX + 11, pillY + pillH / 2, 3, onPill);
  drawTextCentredY(gfx, pillFont, headline, pillX + 20, pillY, pillH, onPill);

  // Disruption details: the largest font that fits, else page through.
  singleIsNote = reason.length() == 0;
  String text = singleIsNote ? (level == CLOSED ? "Closed for the night" : (level == GOOD ? "No reported disruption" : ""))
                             : reason;
  singleCanvas->setFont(FONT_REASON);
  singleCanvas->setTextSize(1);
  singleText = wrapText(singleCanvas, text, S_TEXT_W);
  singleScrolls = (int)singleText.size() * S_LINE_H > S_TEXT_H;
  singleOffset = 0;
  singlePauseUntil = millis() + S_PAUSE_MS;
  drawSingleText();
}

// The text area, drawn off-screen then copied. When the text is taller
// than the area it's drawn twice, one copy after the other, so the loop
// is seamless.
void drawSingleText() {
  Arduino_Canvas *c = singleCanvas;
  c->fillScreen(COL_CARD);
  c->setFont(FONT_REASON);
  c->setTextSize(1);
  c->setTextWrap(false);
  int n = singleText.size();
  int blockH = n * S_LINE_H;

  if (singleIsNote) {
    // Short note: centred, grey.
    int top = (S_TEXT_H - blockH) / 2;
    for (int i = 0; i < n; i++) {
      int x = (S_TEXT_W - textWidth(c, singleText[i])) / 2;
      drawTextCentredY(c, FONT_REASON, singleText[i], x, top + i * S_LINE_H, S_LINE_H, COL_DIM);
    }
  } else {
    int copies = singleScrolls ? 2 : 1;
    for (int k = 0; k < copies; k++) {
      int base = k * (blockH + S_SCROLL_GAP) - singleOffset;
      for (int i = 0; i < n; i++) {
        int y = base + i * S_LINE_H;
        if (y + S_LINE_H < 0 || y > S_TEXT_H) continue;  // off the area
        drawTextCentredY(c, FONT_REASON, singleText[i], 0, y, S_LINE_H, COL_TEXT);
      }
    }
  }
  flushSub(c, S_TEXT_X, S_TEXT_Y, S_TEXT_W, S_TEXT_H);
}

// What goes under the pill: the disruption reason, or a short note.
String reasonText(const LineRow &row) {
  if (row.reason.length()) return row.reason;
  Level level = levelFor(row.severity);
  if (level == GOOD) return "No reported disruption";
  if (level == CLOSED) return "Closed for the night";
  return "";
}

// Draw the reason strip, scrolling it one pixel per call if it's wider
// than the strip (advance = true from the loop).
void drawReason(int i, bool advance) {
  const LineRow &row = lines[i];
  Arduino_Canvas *c = reasonCanvas[i];
  int textW = reasonWidth[i];
  bool scrolls = textW > REASON_W;
  if (advance && !scrolls) return;  // static text: nothing to animate

  String text = reasonText(row);
  uint16_t colour = row.reason.length() ? COL_TEXT : COL_DIM;

  c->fillScreen(COL_CARD);
  c->setFont(FONT_SMALL);
  c->setTextSize(1);
  c->setTextWrap(false);
  c->setTextColor(colour);
  const int baseline = 8;  // FONT_SMALL cap height; descenders below

  if (scrolls) {
    if (advance) scrollOffset[i] = (scrollOffset[i] + 1) % (textW + SCROLL_GAP);
    int x = -scrollOffset[i];
    c->setCursor(x, baseline);
    c->print(text);
    c->setCursor(x + textW + SCROLL_GAP, baseline);
    c->print(text);
  } else {
    c->setCursor(0, baseline);
    c->print(text);
  }
  flushSub(c, RIGHT_X, CARD_TOP + i * (CARD_H + CARD_GAP) + REASON_DY, REASON_W, REASON_H);
}

// =====================================================================
//                              WEATHER
// =====================================================================
const int W_CARD_Y = 3;
const int W_CARD_H = 148;
const int W_CARD_W = 154;
const int W_PAD    = 7;

void showWeather(JsonArray items, const String &title) {
  String key;
  serializeJson(items, key);
  key += title;
  if (title != weatherTitle) {
    weatherTitle = title;
    lastSecondShown = -1;  // bottom row shows the place name
  }
  if (key == weatherKey) return;  // nothing changed: don't redraw
  weatherKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, W_BG);
  if (items.size() == 0) {
    showMessage("No forecast available", W_DIM);
    return;
  }
  for (int i = 0; i < 2 && i < (int)items.size(); i++) {
    drawWeatherCard(items[i].as<JsonObject>(), 4 + i * (W_CARD_W + 4));
  }
}

String deg(int t) { return String(t) + DEG; }

// Pill colour from the clothing tip: cold blue -> warm orange.
uint16_t wearColour(const String &wear) {
  if (wear.startsWith("Warm coat"))   return gfx->color565(70, 110, 230);
  if (wear.startsWith("Coat"))        return gfx->color565(40, 130, 210);
  if (wear.startsWith("Jacket"))      return gfx->color565(20, 145, 150);
  if (wear.startsWith("Light layer")) return gfx->color565(50, 155, 85);
  return gfx->color565(225, 130, 35);  // T-shirt
}

void drawWeatherCard(JsonObject d, int x) {
  const int y = W_CARD_Y;
  const int innerW = W_CARD_W - 2 * W_PAD;
  bool focus = d["focus"] | false;

  gfx->fillRoundRect(x, y + 1, W_CARD_W, W_CARD_H, 9, W_SHADOW);
  gfx->fillRoundRect(x, y, W_CARD_W, W_CARD_H, 9, W_CARD);
  if (focus) {
    gfx->drawRoundRect(x, y, W_CARD_W, W_CARD_H, 9, W_FOCUS);
    gfx->drawRoundRect(x + 1, y + 1, W_CARD_W - 2, W_CARD_H - 2, 8, W_FOCUS);
  }

  // Header: "TODAY" ... "Sun 29"
  String label = d["label"] | "";
  label.toUpperCase();
  drawTextCentredY(gfx, FONT_PILL, label, x + W_PAD + 2, y + 4, 16, focus ? W_FOCUS : W_TEXT);
  String day = d["day"] | "";
  gfx->setFont(FONT_SMALL);
  drawTextCentredY(gfx, FONT_SMALL, day, x + W_CARD_W - W_PAD - 2 - textWidth(gfx, day), y + 4, 16, W_DIM);

  // Icon, high and low.
  drawWeatherIcon(d["icon"] | "cloud", x + W_PAD + 19, y + 40, 36);
  String high = deg(d["high"] | 0);
  int tx = x + W_PAD + 44;
  drawTextCentredY(gfx, FONT_TEMP, high, tx, y + 24, 32, W_HIGH);
  gfx->setFont(FONT_TEMP);
  tx += textWidth(gfx, high) + 5;
  drawTextCentredY(gfx, FONT_TEMP_LOW, deg(d["low"] | 0), tx, y + 32, 24, W_LOW);

  // Summary.
  gfx->setFont(FONT_MED);
  String summary = fitText(gfx, d["summary"] | "", innerW);
  drawTextCentredY(gfx, FONT_MED, summary, x + W_PAD, y + 59, 12, W_TEXT);

  // Rain (left) and wind (right).
  int chance = d["rain_chance"] | 0;
  String rain = "Rain " + String(chance) + "%";
  drawTextCentredY(gfx, FONT_SMALL, rain, x + W_PAD, y + 73, 10, chance >= 30 ? W_RAIN : W_DIM);
  String wind = "Wind " + String((int)(d["wind"] | 0)) + " km/h";
  gfx->setFont(FONT_SMALL);
  drawTextCentredY(gfx, FONT_SMALL, wind, x + W_CARD_W - W_PAD - textWidth(gfx, wind), y + 73, 10, W_DIM);

  gfx->drawFastHLine(x + W_PAD, y + 87, innerW, W_LINE);

  // Morning / afternoon / evening.
  const char *short_labels[] = {"Morn", "Aft", "Eve"};
  JsonArray parts = d["parts"].as<JsonArray>();
  int colW = innerW / 3;
  for (int i = 0; i < 3 && i < (int)parts.size(); i++) {
    JsonObject p = parts[i];
    int cx = x + W_PAD + i * colW;
    drawTextCentredY(gfx, FONT_SMALL, short_labels[i], cx + 2, y + 92, 9, W_DIM);
    drawWeatherIcon(p["icon"] | "cloud", cx + 10, y + 113, 19);
    if (!p["temp"].isNull()) {
      drawTextCentredY(gfx, FONT_PART, deg(p["temp"].as<int>()), cx + 22, y + 105, 16, W_TEXT);
    }
  }

  // What to wear.
  String wear = d["wear"] | "";
  const int pillY = y + 127, pillH = 18;
  gfx->fillRoundRect(x + W_PAD, pillY, innerW, pillH, pillH / 2, wearColour(wear));
  const uint8_t *font = FONT_PILL;
  gfx->setFont(font);
  if (textWidth(gfx, wear) > innerW - 12) { font = FONT_PILL_SM; gfx->setFont(font); }
  wear = fitText(gfx, wear, innerW - 12);
  drawTextCentredY(gfx, font, wear, x + W_PAD + (innerW - textWidth(gfx, wear)) / 2, pillY, pillH, WHITE);
}

// ---------- icons, drawn from shapes; size is roughly the width ----------
const uint16_t ICON_SUN   = 0xFD60;  // deep yellow, visible on light grey
const uint16_t ICON_DROP  = 0x2C7D;  // blue

void drawSun(int cx, int cy, float k) {
  for (int a = 0; a < 8; a++) {
    float ang = a * PI / 4;
    gfx->drawLine(cx + cos(ang) * 11 * k, cy + sin(ang) * 11 * k,
                  cx + cos(ang) * 15 * k, cy + sin(ang) * 15 * k, ICON_SUN);
  }
  gfx->fillCircle(cx, cy, 8 * k, ICON_SUN);
}

void drawCloud(int cx, int cy, float k, uint16_t colour) {
  gfx->fillCircle(cx - 7 * k, cy + 2 * k, 6 * k, colour);
  gfx->fillCircle(cx + 1 * k, cy - 3 * k, 8.5 * k, colour);
  gfx->fillCircle(cx + 9 * k, cy + 2 * k, 6 * k, colour);
  gfx->fillRect(cx - 7 * k, cy + 2 * k, 16 * k, 6 * k + 1, colour);
}

void drawWeatherIcon(const String &kind, int cx, int cy, int size) {
  float k = size / 34.0;
  uint16_t cloud = W_CLOUD;
  uint16_t darkCloud = W_CLOUD_DARK;

  if (kind == "sun") {
    drawSun(cx, cy, k * 1.1);
  } else if (kind == "partly") {
    drawSun(cx + 5 * k, cy - 6 * k, k * 0.8);
    drawCloud(cx - 2 * k, cy + 4 * k, k * 0.9, cloud);
  } else if (kind == "fog") {
    for (int i = 0; i < 4; i++) {
      int w = (i % 2 ? 22 : 28) * k;
      gfx->fillRoundRect(cx - w / 2, cy - 9 * k + i * 6 * k, w, max(2, (int)(2.5 * k)), 1, cloud);
    }
  } else if (kind == "rain" || kind == "drizzle" || kind == "snow" || kind == "storm") {
    drawCloud(cx, cy - 4 * k, k, kind == "storm" ? darkCloud : cloud);
    for (int i = -1; i <= 1; i++) {
      int dx = cx + i * 7 * k, dy = cy + 9 * k;
      if (kind == "rain") {
        gfx->drawLine(dx + 2 * k, dy, dx - 1 * k, dy + 6 * k, ICON_DROP);
        gfx->drawLine(dx + 2 * k + 1, dy, dx - 1 * k + 1, dy + 6 * k, ICON_DROP);
      } else if (kind == "drizzle") {
        gfx->fillCircle(dx, dy + 3 * k, max(1, (int)(1.3 * k)), ICON_DROP);
      } else if (kind == "snow") {
        int r = max(2, (int)(2.5 * k));
        gfx->drawLine(dx - r, dy + 3 * k, dx + r, dy + 3 * k, W_SNOW);
        gfx->drawLine(dx, dy + 3 * k - r, dx, dy + 3 * k + r, W_SNOW);
      }
    }
    if (kind == "storm") {
      gfx->fillTriangle(cx + 1 * k, cy + 3 * k, cx + 6 * k, cy + 3 * k, cx - 2 * k, cy + 12 * k, ICON_SUN);
      gfx->fillTriangle(cx - 1 * k, cy + 9 * k, cx + 5 * k, cy + 9 * k, cx - 3 * k, cy + 17 * k, ICON_SUN);
    }
  } else {  // cloud
    drawCloud(cx, cy, k * 1.05, cloud);
  }
}

// =====================================================================
//                               PHOTO
// =====================================================================
void showPhoto(JsonArray items) {
  if (items.size() == 0) {
    if (photoId != "none") {
      photoId = "none";
      photoTaken = photoAgo = "";
      showMessage("No photo available", footerColour());
      lastSecondShown = -1;
    }
    return;
  }
  JsonObject p = items[0];
  String taken = p["taken"] | "";
  String ago = p["ago"] | "";
  if (taken != photoTaken || ago != photoAgo) {
    photoTaken = taken;
    photoAgo = ago;
    lastSecondShown = -1;  // bottom row shows the date
  }
  String id = p["id"] | "";
  if (id == photoId) return;
  int w = min((int)(p["width"] | 320), 320);
  int h = min((int)(p["height"] | 155), (int)BOTTOM_ROW_Y);
  Serial.print("Photo: ");
  Serial.println(id);
  if (drawPhoto(serverRoot + String(p["url"] | ""), w, h)) {
    photoId = id;
  } else if (photoId == "" || photoId == "none") {
    showMessage("Couldn't load the photo", footerColour());
  }
  // On failure the next fetch tries again.
}

// Stream raw RGB565 pixels (little-endian, row by row) onto the screen.
bool drawPhoto(const String &url, int w, int h) {
  HTTPClient http;
  http.setTimeout(10000);
  http.begin(url);
  if (http.GET() != HTTP_CODE_OK) {
    http.end();
    return false;
  }
  WiFiClient *stream = http.getStreamPtr();
  uint8_t *bytes = (uint8_t *)photoRow;
  const size_t need = w * 2;
  for (int y = 0; y < h; y++) {
    size_t got = 0;
    unsigned long lastData = millis();
    while (got < need) {
      int avail = stream->available();
      if (avail > 0) {
        got += stream->readBytes(bytes + got, min((size_t)avail, need - got));
        lastData = millis();
      } else if (!http.connected() || millis() - lastData > 5000) {
        http.end();
        return false;
      } else {
        delay(1);
      }
    }
    gfx->draw16bitRGBBitmap(0, y, photoRow, w, 1);
    if (y % 31 == 30) showScreen();  // reveal it as it arrives
  }
  http.end();
  showScreen();
  return true;
}

// =====================================================================
//                          SHARED DRAWING
// =====================================================================
// Bus: black. Tube and weather: white.
uint16_t screenBg() {
  if (currentMode == MODE_PHOTO) return BLACK;
  if (currentMode == MODE_TUBE) return WHITE;
  if (currentMode == MODE_WEATHER) return W_BG;
  return BLACK;
}

uint16_t footerColour() {
  if (currentMode == MODE_PHOTO) return gfx->color565(190, 190, 190);
  if (currentMode == MODE_TUBE) return COL_FOOTER;
  if (currentMode == MODE_WEATHER) return COL_FOOTER;
  return ORANGE;
}

void drawBottomRow(int countdown) {
  gfx->fillRect(0, BOTTOM_ROW_Y, SCREEN_WIDTH, BOTTOM_ROW_HEIGHT, screenBg());
  gfx->setFont(FONT_SMALL);
  gfx->setTextSize(1);
  uint16_t colour = footerColour();
  char buf[9];
  struct tm timeinfo;

  if (currentMode == MODE_PHOTO) {
    // Date taken (left), how long ago or the wake countdown (centre), clock (right).
    drawTextCentredY(gfx, FONT_SMALL, photoTaken, 5, BOTTOM_ROW_Y, BOTTOM_ROW_HEIGHT, colour);
    String mid = photoAgo;
    uint16_t midColour = colour;
    if (isOffline()) {
      mid = offlineText();
      midColour = COL_SEVERE;
    } else if (!scheduledOn && awake()) {
      unsigned long left = (wakeUntil - millis()) / 1000;
      char wbuf[24];
      snprintf(wbuf, sizeof(wbuf), "Screen off in %lu:%02lu", left / 60, left % 60);
      mid = wbuf;
    }
    drawTextCentredY(gfx, FONT_SMALL, mid, (SCREEN_WIDTH - textWidth(gfx, mid)) / 2,
                     BOTTOM_ROW_Y, BOTTOM_ROW_HEIGHT, midColour);
    time_t now = time(nullptr);
    localtime_r(&now, &timeinfo);
    snprintf(buf, sizeof(buf), "%02d:%02d", timeinfo.tm_hour, timeinfo.tm_min);
    drawTextCentredY(gfx, FONT_SMALL, buf, SCREEN_WIDTH - 5 - textWidth(gfx, buf),
                     BOTTOM_ROW_Y, BOTTOM_ROW_HEIGHT, colour);
    showScreen();
    return;
  }

  // Current time (left)
  time_t now = time(nullptr);
  localtime_r(&now, &timeinfo);
  snprintf(buf, sizeof(buf), "%02d:%02d:%02d", timeinfo.tm_hour, timeinfo.tm_min, timeinfo.tm_sec);
  drawTextCentredY(gfx, FONT_SMALL, buf, 5, BOTTOM_ROW_Y, BOTTOM_ROW_HEIGHT, colour);

  // Countdown (center)
  String cdText = "Update in " + String(countdown) + "s";
  uint16_t cdColour = colour;
  if (isOffline()) {
    // Offline: say so in red instead of the countdown.
    cdText = offlineText();
    cdColour = COL_SEVERE;
  } else if (!scheduledOn && awake()) {
    // Woken by the button: show when the screen goes off instead.
    unsigned long left = (wakeUntil - millis()) / 1000;
    char wbuf[24];
    snprintf(wbuf, sizeof(wbuf), "Screen off in %lu:%02lu", left / 60, left % 60);
    cdText = wbuf;
  } else if (currentMode == MODE_WEATHER && weatherTitle.length()) {
    cdText = weatherTitle + "  \xC2\xB7  " + cdText;  // "London · Update in 9s"
  }
  drawTextCentredY(gfx, FONT_SMALL, cdText, (SCREEN_WIDTH - textWidth(gfx, cdText)) / 2,
                   BOTTOM_ROW_Y, BOTTOM_ROW_HEIGHT, cdColour);

  // Last fetch (right)
  if (lastFetchTime != 0) {
    localtime_r(&lastFetchTime, &timeinfo);
    snprintf(buf, sizeof(buf), "%02d:%02d:%02d", timeinfo.tm_hour, timeinfo.tm_min, timeinfo.tm_sec);
    drawTextCentredY(gfx, FONT_SMALL, buf, SCREEN_WIDTH - 5 - textWidth(gfx, buf),
                     BOTTOM_ROW_Y, BOTTOM_ROW_HEIGHT, colour);
  }
  showScreen();
}

// One-off message in the bottom row (e.g. after a button press).
void drawBottomStatus(const String &msg) {
  gfx->fillRect(0, BOTTOM_ROW_Y, SCREEN_WIDTH, BOTTOM_ROW_HEIGHT, screenBg());
  gfx->setFont(FONT_SMALL);
  gfx->setTextSize(1);
  drawTextCentredY(gfx, FONT_SMALL, msg, (SCREEN_WIDTH - textWidth(gfx, msg)) / 2,
                   BOTTOM_ROW_Y, BOTTOM_ROW_HEIGHT, footerColour());
  showScreen();
}

// A small canvas drawn straight to the display (scrolling text): also
// copy it into the full-screen buffer so screenshots include it.
void flushSub(Arduino_Canvas *c, int x, int y, int w, int h) {
  c->flush();
  gfx->draw16bitRGBBitmap(x, y, c->getFramebuffer(), w, h);
}

// Upload the full-screen buffer (raw RGB565, little-endian) for the live
// preview on the form.
void uploadScreenshot() {
  HTTPClient http;
  http.setTimeout(10000);
  http.begin(serverRoot + "/preview");
  http.addHeader("Content-Type", "application/octet-stream");
  http.addHeader("X-Screen", screenOn ? "on" : "off");
  int code = http.POST((uint8_t *)gfx->getFramebuffer(), SCREEN_WIDTH * 170 * 2);
  http.end();
  Serial.print("Screenshot upload: ");
  Serial.println(code);
}
