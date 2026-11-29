/*
 * ESP32-C6-LCD-1.9 Bus / Tube Display
 *
 * One firmware with two displays. Every 15 seconds the board calls the
 * backend's GET /display, which returns
 *     {"mode": "bus" | "tube", "items": [...]}
 * and draws whichever display the mode names. The mode is picked on the
 * backend's web form (http://<server>:8008/), so switching needs no
 * reflash.
 *
 * BUS display
 * - Up to 5 rows: route, destination, minutes until due
 * - Rows slide in when the list of routes/destinations changes
 * - LEDs for TARGET_ROUTE: not present -> green, due <= 3 min -> red,
 *   due <= 5 min -> orange, later -> green
 *
 * TUBE display
 * - A card per line: TfL-coloured stripe, line name, status badge
 *   (green good / amber minor / red severe or closed / grey overnight),
 *   on a white background
 * - Disruption details scroll under the line name when they don't fit
 * - LEDs show the worst status across the lines (off when all closed)
 *
 * Both have the same bottom row:
 *     Left: current London time HH:MM:SS
 *     Center: countdown to next fetch
 *     Right: last successful fetch HH:MM:SS
 *
 * secrets.h: WIFI_SSID, WIFI_PASSWORD, SERVER_URL, TARGET_ROUTE.
 * The display URL is SERVER_URL with "/buses" replaced by "/display",
 * unless secrets.h defines DISPLAY_URL. Flash with ./board.sh.
 */

#include <Arduino_GFX_Library.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <Adafruit_NeoPixel.h>
#include <time.h>
#include "secrets.h"  // WIFI_SSID, WIFI_PASSWORD, SERVER_URL, TARGET_ROUTE

// ================= PINS =================
#define TFT_CS    7
#define TFT_DC    6
#define TFT_RST   14
#define TFT_MOSI  4
#define TFT_SCLK  5
#define TFT_BL    10

#define LED_PIN   3
#define LED_COUNT 2

// ================= DISPLAY ==============
Arduino_DataBus *bus = new Arduino_HWSPI(TFT_DC, TFT_CS, TFT_SCLK, TFT_MOSI);
Arduino_GFX *gfx = new Arduino_ST7789(bus, TFT_RST, 1, false, 170, 320, 35, 0, 35, 0);

// ================= LED ==================
Adafruit_NeoPixel strip(LED_COUNT, LED_PIN, NEO_RGB + NEO_KHZ800);

// ================= SHARED LAYOUT ========
const int SCREEN_WIDTH = 320;
const int BOTTOM_ROW_Y = 155;
const int BOTTOM_ROW_HEIGHT = 15;

const unsigned long REFRESH_MS = 15000;

// ================= COLOURS ==============
const uint16_t BLACK  = 0x0000;
const uint16_t RED    = 0xF800;
const uint16_t ORANGE = 0xFD20;
const uint16_t WHITE  = 0xFFFF;
// Tube display palette (light theme: white background).
uint16_t COL_CARD, COL_TEXT, COL_DIM, COL_GOOD, COL_MINOR, COL_SEVERE, COL_CLOSED, COL_FOOTER;

// ================= STATE ================
enum Mode { MODE_NONE, MODE_BUS, MODE_TUBE };
Mode currentMode = MODE_NONE;
String displayUrl;
time_t lastFetchTime = 0;
bool haveData = false;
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
// Declared up here so Arduino's generated prototypes can see it.
enum Level { GOOD, MINOR, SEVERE, CLOSED };

struct LineRow {
  String name;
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
const int STRIPE_W   = 8;
const int TEXT_X     = CARD_X + STRIPE_W + 8;
const int REASON_W   = CARD_X + CARD_W - 8 - TEXT_X;
const int REASON_H   = 8;   // text size 1 is 8px tall
const int REASON_DY  = 31;  // reason strip offset within a card
const unsigned long SCROLL_MS = 35;
const int SCROLL_GAP = 48;

LineRow lines[MAX_LINES];
int lineCount = 0;
Arduino_Canvas *reasonCanvas[MAX_LINES];  // off-screen strips: no flicker
int scrollOffset[MAX_LINES];

// ================= SETUP ================
void setup() {
  Serial.begin(115200);

  strip.begin();
  strip.setBrightness(50);
  strip.fill(strip.Color(0, 255, 0));
  strip.show();

  pinMode(TFT_BL, OUTPUT);
  digitalWrite(TFT_BL, HIGH);

  gfx->begin();
  gfx->invertDisplay(true);
  gfx->fillScreen(BLACK);

  COL_CARD   = gfx->color565(236, 239, 243);
  COL_TEXT   = gfx->color565(20, 22, 28);
  COL_DIM    = gfx->color565(105, 111, 122);
  COL_GOOD   = gfx->color565(0, 150, 60);
  COL_MINOR  = gfx->color565(245, 160, 0);
  COL_SEVERE = gfx->color565(210, 30, 30);
  COL_CLOSED = gfx->color565(120, 120, 120);
  COL_FOOTER = gfx->color565(70, 75, 85);

  for (int i = 0; i < MAX_LINES; i++) {
    int y = CARD_TOP + i * (CARD_H + CARD_GAP) + REASON_DY;
    reasonCanvas[i] = new Arduino_Canvas(REASON_W, REASON_H, gfx, TEXT_X, y);
    reasonCanvas[i]->begin(GFX_SKIP_OUTPUT_BEGIN);
    scrollOffset[i] = 0;
  }

#ifdef DISPLAY_URL
  displayUrl = DISPLAY_URL;
#else
  displayUrl = SERVER_URL;
  displayUrl.replace("/buses", "/display");
#endif

  gfx->setTextSize(2);
  gfx->setTextColor(ORANGE);
  gfx->setCursor(10, 70);
  gfx->println("Connecting WiFi...");

  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
  }

  gfx->fillScreen(BLACK);
  gfx->setCursor(10, 70);
  gfx->println("WiFi Connected!");
  Serial.println("\nWiFi Connected!");
  Serial.print("IP: ");
  Serial.println(WiFi.localIP());
  Serial.print("Display URL path: ");
  Serial.println(displayUrl.substring(displayUrl.lastIndexOf('/')));
  delay(1000);

  configTime(0, 0, "pool.ntp.org", "time.nist.gov");
  setenv("TZ", "Europe/London", 1);
  tzset();

  gfx->fillScreen(BLACK);
  fetchAndDisplay();
}

// ================= LOOP =================

void loop() {
  unsigned long now = millis();

  if ((long)(now - nextFetchAt) >= 0) {
    fetchAndDisplay();
    now = millis();
  }

  long remaining = (long)(nextFetchAt - now) / 1000 + 1;
  if (remaining != lastSecondShown) {
    lastSecondShown = remaining;
    drawBottomRow((int)remaining);
  }

  if (currentMode == MODE_TUBE && now - lastScrollAt >= SCROLL_MS) {
    lastScrollAt = now;
    for (int i = 0; i < lineCount; i++) drawReason(i, true);
  }

  delay(5);
}

// ================= FETCH ================
bool fetchHTTP(String &payload) {
  const int maxRetries = 3;
  for (int attempt = 1; attempt <= maxRetries; attempt++) {
    if (WiFi.status() != WL_CONNECTED) {
      WiFi.reconnect();
      delay(500);
    }

    HTTPClient http;
    http.setTimeout(5000);
    http.begin(displayUrl);
    int httpCode = http.GET();
    if (httpCode == HTTP_CODE_OK) {
      payload = http.getString();
      http.end();
      return true;
    }
    http.end();
    delay(300);
  }
  return false;
}

void fetchAndDisplay() {
  nextFetchAt = millis() + REFRESH_MS;

  String payload;
  if (!fetchHTTP(payload)) {
    // Keep the last good screen; the stale "last fetch" time in the
    // bottom row shows it's out of date.
    if (!haveData) displayError("HTTP Error");
    return;
  }

  JsonDocument doc;
  if (deserializeJson(doc, payload) || !doc["items"].is<JsonArray>()) {
    if (!haveData) displayError("JSON Error");
    return;
  }

  String modeName = doc["mode"] | "bus";
  Mode mode = (modeName == "tube") ? MODE_TUBE : MODE_BUS;

  bool switched = mode != currentMode;
  if (switched) {
    Serial.print("Mode: ");
    Serial.println(modeName);
    currentMode = mode;
    gfx->fillScreen(screenBg());
    lastSecondShown = -1;  // redraw the bottom row in the new colours
    previousBusCount = 0;
    lineCount = 0;
  }

  JsonArray items = doc["items"].as<JsonArray>();
  if (mode == MODE_TUBE) showTube(items);
  else showBuses(items, switched);

  haveData = true;
  lastFetchTime = time(nullptr);
}

// =====================================================================
//                               BUS
// =====================================================================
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

  bool hasTargetRoute = false;
  int earliestDue = 999;
  int y = 8;
  const int rowHeight = 30;

  for (int i = 0; i < count; i++) {
    if (current[i].route == TARGET_ROUTE) {
      hasTargetRoute = true;
      if (current[i].due < earliestDue) earliestDue = current[i].due;
    }

    if (hasChanges) {
      for (int xOffset = -40; xOffset <= 0; xOffset += 8) {
        gfx->fillRect(0, y - 2, SCREEN_WIDTH, rowHeight, BLACK);
        drawBusRow(current[i], y, xOffset);
        delay(12);
      }
    } else {
      drawBusRow(current[i], y, 0);
    }

    if (i < count - 1) {
      gfx->drawLine(0, y + rowHeight - 4, SCREEN_WIDTH, y + rowHeight - 4, 0x39E7);
    }
    y += rowHeight;
  }

  updateBusLED(hasTargetRoute, earliestDue);
}

void drawBusRow(const BusRow &row, int y, int xOffset) {
  gfx->setTextSize(2);
  gfx->setTextColor(0x07FF);
  gfx->setCursor(5 + xOffset, y);
  gfx->print(row.route);

  gfx->setTextColor(ORANGE);
  gfx->setCursor(60 + xOffset, y);
  String dest = row.dest;
  if (dest.length() > 16) dest = dest.substring(0, 13) + "...";
  gfx->print(dest);

  String dueText = (row.due == 0) ? "Due" : String(row.due) + "m";
  int16_t x1, y1;
  uint16_t w, h;
  gfx->getTextBounds(dueText, 0, 0, &x1, &y1, &w, &h);
  gfx->setTextColor(0xFFE0);
  gfx->setCursor(SCREEN_WIDTH - 8 - w + xOffset, y);
  gfx->print(dueText);
}

void updateBusLED(bool hasTarget, int due) {
  uint32_t colour;
  if (!hasTarget)     colour = strip.Color(0, 255, 0);
  else if (due <= 3)  colour = strip.Color(255, 0, 0);
  else if (due <= 5)  colour = strip.Color(255, 165, 0);
  else                colour = strip.Color(0, 255, 0);
  strip.fill(colour);
  strip.show();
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

// TfL line colours.
uint16_t lineColour(const String &name) {
  String n = name;
  n.toLowerCase();
  if (n == "northern")           return gfx->color565(0, 0, 0);
  if (n == "victoria")           return gfx->color565(0, 152, 212);
  if (n == "district")           return gfx->color565(0, 125, 50);
  if (n == "bakerloo")           return gfx->color565(178, 99, 0);
  if (n == "central")            return gfx->color565(220, 36, 31);
  if (n == "circle")             return gfx->color565(255, 200, 10);
  if (n == "hammersmith & city") return gfx->color565(245, 137, 166);
  if (n == "jubilee")            return gfx->color565(131, 141, 147);
  if (n == "metropolitan")       return gfx->color565(155, 0, 88);
  if (n == "piccadilly")         return gfx->color565(0, 25, 168);
  if (n == "waterloo & city")    return gfx->color565(147, 206, 186);
  if (n == "elizabeth")          return gfx->color565(105, 80, 161);
  return COL_DIM;
}

void showTube(JsonArray items) {
  int count = min(MAX_LINES, (int)items.size());
  for (int i = 0; i < count; i++) {
    JsonObject l = items[i];
    String name     = l["line"] | "?";
    String headline = l["headline"] | (l["status"] | "Unknown");
    String reason   = l["reason"] | "";
    int severity    = l["severity"].isNull() ? -1 : l["severity"].as<int>();

    bool changed = i >= lineCount || lines[i].name != name ||
                   lines[i].headline != headline || lines[i].reason != reason ||
                   lines[i].severity != severity;
    lines[i] = {name, headline, reason, severity};
    if (changed) {
      scrollOffset[i] = 0;
      drawCard(i);
    }
  }

  for (int i = count; i < lineCount; i++) {
    int y = CARD_TOP + i * (CARD_H + CARD_GAP);
    gfx->fillRect(CARD_X, y, CARD_W, CARD_H, screenBg());
  }
  lineCount = count;

  updateTubeLED();
}

void drawCard(int i) {
  const LineRow &row = lines[i];
  int y = CARD_TOP + i * (CARD_H + CARD_GAP);

  // Card with a squared-off coloured stripe on the left.
  gfx->fillRoundRect(CARD_X, y, CARD_W, CARD_H, 6, COL_CARD);
  gfx->fillRoundRect(CARD_X, y, STRIPE_W + 6, CARD_H, 6, lineColour(row.name));
  gfx->fillRect(CARD_X + STRIPE_W, y, 6, CARD_H, COL_CARD);

  gfx->setTextSize(2);
  gfx->setTextColor(COL_TEXT);
  gfx->setCursor(TEXT_X, y + 8);
  gfx->print(row.name);

  // Status badge, right-aligned; size 2 text if it fits, else size 1.
  int16_t x1, y1;
  uint16_t w, h;
  uint8_t size = 2;
  gfx->getTextBounds(row.headline, 0, 0, &x1, &y1, &w, &h);
  if (w > 168) {
    size = 1;
    gfx->setTextSize(size);
    gfx->getTextBounds(row.headline, 0, 0, &x1, &y1, &w, &h);
  }
  const int badgeH = 22;
  int badgeW = w + 14;
  int badgeX = CARD_X + CARD_W - 6 - badgeW;
  int badgeY = y + 5;
  gfx->fillRoundRect(badgeX, badgeY, badgeW, badgeH, badgeH / 2, levelColour(levelFor(row.severity)));
  gfx->setTextColor(levelFor(row.severity) == MINOR ? COL_TEXT : WHITE);
  gfx->setCursor(badgeX + 7, badgeY + (badgeH - (size == 2 ? 14 : 7)) / 2);
  gfx->print(row.headline);

  drawReason(i, false);
}

// Second line of a card: the disruption reason, scrolling if it's wider
// than the card. With no reason it shows a short dim note instead.
void drawReason(int i, bool advance) {
  const LineRow &row = lines[i];
  Arduino_Canvas *c = reasonCanvas[i];

  String text = row.reason;
  uint16_t colour = COL_DIM;
  if (text.length() == 0) {
    Level level = levelFor(row.severity);
    if (level == GOOD)        text = "No reported disruption";
    else if (level == CLOSED) text = "Closed for the night";
  } else {
    colour = COL_TEXT;
  }

  int textW = text.length() * 6;  // text size 1: 6px per character
  bool scrolls = textW > REASON_W;
  if (advance && !scrolls) return;  // static text: nothing to animate

  c->fillScreen(COL_CARD);
  c->setTextSize(1);
  c->setTextWrap(false);
  c->setTextColor(colour);

  if (scrolls) {
    if (advance) scrollOffset[i] = (scrollOffset[i] + 1) % (textW + SCROLL_GAP);
    int x = -scrollOffset[i];
    c->setCursor(x, 0);
    c->print(text);
    c->setCursor(x + textW + SCROLL_GAP, 0);
    c->print(text);
  } else {
    c->setCursor(0, 0);
    c->print(text);
  }
  c->flush();
}

void updateTubeLED() {
  bool anySevere = false, anyMinor = false, anyOpen = false;
  for (int i = 0; i < lineCount; i++) {
    Level level = levelFor(lines[i].severity);
    if (level == SEVERE) anySevere = true;
    if (level == MINOR) anyMinor = true;
    if (level != CLOSED) anyOpen = true;
  }

  uint32_t colour;
  if (anySevere)      colour = strip.Color(255, 0, 0);
  else if (anyMinor)  colour = strip.Color(255, 165, 0);
  else if (anyOpen)   colour = strip.Color(0, 255, 0);
  else                colour = strip.Color(0, 0, 0);
  strip.fill(colour);
  strip.show();
}

// =====================================================================
//                          SHARED DRAWING
// =====================================================================
void drawBottomRow(int countdown) {
  gfx->fillRect(0, BOTTOM_ROW_Y, SCREEN_WIDTH, BOTTOM_ROW_HEIGHT, screenBg());
  gfx->setTextSize(1);
  gfx->setTextColor(currentMode == MODE_TUBE ? COL_FOOTER : ORANGE);

  // Current time (left)
  time_t now = time(nullptr);
  struct tm timeinfo;
  localtime_r(&now, &timeinfo);
  char buf[9];
  snprintf(buf, sizeof(buf), "%02d:%02d:%02d", timeinfo.tm_hour, timeinfo.tm_min, timeinfo.tm_sec);
  gfx->setCursor(5, BOTTOM_ROW_Y);
  gfx->print(buf);

  // Countdown (center)
  String cdText = "Update " + String(countdown) + "s";
  int16_t x1, y1;
  uint16_t w, h;
  gfx->getTextBounds(cdText, 0, 0, &x1, &y1, &w, &h);
  gfx->setCursor((SCREEN_WIDTH - w) / 2, BOTTOM_ROW_Y);
  gfx->print(cdText);

  // Last fetch (right)
  if (lastFetchTime != 0) {
    localtime_r(&lastFetchTime, &timeinfo);
    snprintf(buf, sizeof(buf), "%02d:%02d:%02d", timeinfo.tm_hour, timeinfo.tm_min, timeinfo.tm_sec);
    gfx->getTextBounds(buf, 0, 0, &x1, &y1, &w, &h);
    gfx->setCursor(SCREEN_WIDTH - 5 - w, BOTTOM_ROW_Y);
    gfx->print(buf);
  }
}

// Bus display is black, tube display is white.
uint16_t screenBg() {
  return currentMode == MODE_TUBE ? WHITE : BLACK;
}

void displayError(const char* msg) {
  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, screenBg());
  gfx->setTextSize(2);
  gfx->setTextColor(RED);
  gfx->setCursor(40, 70);
  gfx->println(msg);
}
