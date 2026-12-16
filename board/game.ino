// game.ino: the games. A triple-click switches the board to them (the
// server then answers mode "game" with the games ticked on the settings
// page and the one showing); BOOT moves to the next game (the server keeps
// which), holding BOOT plays it. Games are played here on the board (the
// timing can't go through the server); at the end the score goes to the
// server, which keeps the board's best in each. While a game is on, loop()
// hands everything to gameLoop(): no check-ins, no auto-rotate, and BOOT is
// only the game's button (read directly, timed from the moment it goes
// down). This file has the picker, what every game shares and the reaction
// game; the others are game_*.ino, each with a start, a tick (every loop)
// and a press. Shared state and the GameState/GameKind enums are in
// board.ino.

const int GAME_PAD = 12;
const int GAME_HEAD_H = 24;
const unsigned long GAME_WAIT_MIN_MS = 1500;   // green comes after 1.5-4 s
const unsigned long GAME_WAIT_SPAN_MS = 2500;
const unsigned long GAME_MISS_MS = 2000;       // no press by then: missed
const unsigned long GAME_PAUSE_MS = 1300;      // a go's time (or "Too soon") stays this long
const unsigned long GAME_DONE_MS = 12000;      // the result, unless BOOT ends it sooner
const unsigned long GAME_TOO_SOON_US = 100000; // under 100 ms can't be a reaction
const int GAME_MAX_MISSES = 3;                 // missed in a row: nobody's playing
const unsigned long GAME_HOLD_ON_MS = 2000;    // BOOT still down this long after the game started
const unsigned long GAME_IDLE_MS = 15000;      // no press this long in a game: it ends

int gameTimes[GAME_MAX_ROUNDS];
int gameDone = 0;                // reaction goes played
int gameMisses = 0;              // missed in a row
unsigned long gameAt = 0;        // millis(): when the current stage ends
unsigned long gameGoUs = 0;      // micros(): when green appeared
bool gameRawDown = false;        // BOOT as the game last saw it
unsigned long gameRawAt = 0;     // millis() of its last change (debounce)
unsigned long gamePressAt = 0;   // millis() of the last press in a game
String gameId = "reaction", gameBestText, gameExtraText, gameHow;

uint16_t gameAccent() { return darkTheme ? gfx->color565(255, 90, 90) : gfx->color565(210, 40, 50); }
uint16_t gameGreen() { return gfx->color565(0, 200, 90); }
uint16_t gameGold() { return darkTheme ? gfx->color565(255, 200, 40) : gfx->color565(200, 140, 0); }

// A colour round the wheel (deg), for blocks and the like.
uint16_t gameHue(int deg) {
  float h = (deg % 360) / 60.0, v = darkTheme ? 0.95 : 0.8, c = v * 0.7;
  float x = c * (1 - fabs(fmod(h, 2) - 1)), m = v - c, r = 0, g = 0, b = 0;
  if (h < 1) { r = c; g = x; } else if (h < 2) { r = x; g = c; } else if (h < 3) { g = c; b = x; }
  else if (h < 4) { g = x; b = c; } else if (h < 5) { r = x; b = c; } else { r = c; b = x; }
  return gfx->color565((r + m) * 255, (g + m) * 255, (b + m) * 255);
}

// Send rows y..y+h of the screen buffer to the screen: much quicker than
// showScreen() for a game redrawing only part of it every frame.
void gameFlushRows(int y, int h) {
  if (y < 0) { h += y; y = 0; }
  if (y + h > 170) h = 170 - y;
  if (h <= 0) return;
  tft->draw16bitRGBBitmap(0, y, gfx->getFramebuffer() + y * SCREEN_WIDTH, SCREEN_WIDTH, h);
}

// A target, radius r, centred on (cx, cy).
void drawTarget(int cx, int cy, int r) {
  uint16_t red = gfx->color565(230, 50, 50), white = darkTheme ? WHITE : gfx->color565(255, 235, 235);
  for (int i = 0; i < 4; i++) gfx->fillCircle(cx, cy, r - i * r / 4, i % 2 ? white : red);
}

// Each game's picture on the picker, in a 2r square round (cx, cy).
void gameIcon(GameKind kind, int cx, int cy, int r) {
  uint16_t line = darkTheme ? gfx->color565(90, 90, 100) : gfx->color565(190, 190, 200);
  if (kind == GK_REACTION) drawTarget(cx, cy, r);
  else if (kind == GK_STACK) {
    const int h = r / 3, ws[] = {r * 2, r * 7 / 4, r * 3 / 2, r * 5 / 4, r};
    const int xs[] = {0, r / 8, r / 5, r / 3, r / 3 + 4};
    for (int i = 0; i < 5; i++)
      gfx->fillRoundRect(cx - r + xs[i], cy + r - (i + 1) * (h + 2), ws[i], h, 3, gameHue(i * 40));
  } else if (kind == GK_CLOCK) {
    gfx->fillRoundRect(cx - 6, cy - r - 2, 12, 9, 2, gameAccent());
    for (int i = 0; i < 4; i++) gfx->drawCircle(cx, cy + 4, r - 4 - i, B_TEXT);
    float a = 1.0;  // two o'clock
    gfx->drawLine(cx, cy + 4, cx + (r - 12) * sin(a), cy + 4 - (r - 12) * cos(a), gameAccent());
    gfx->drawLine(cx + 1, cy + 4, cx + 1 + (r - 12) * sin(a), cy + 4 - (r - 12) * cos(a), gameAccent());
    gfx->fillCircle(cx, cy + 4, 4, gameAccent());
  } else if (kind == GK_SWEET) {
    int h = r * 2 / 3;
    gfx->fillRoundRect(cx - r, cy - h / 2, 2 * r, h, 6, line);
    gfx->fillRect(cx + r / 5, cy - h / 2, r / 3, h, gameGreen());
    gfx->fillTriangle(cx + r / 3 - 6, cy - h / 2 - 12, cx + r / 3 + 6, cy - h / 2 - 12, cx + r / 3, cy - h / 2 - 2, B_TEXT);
    gfx->fillRect(cx + r / 3 - 1, cy - h / 2 - 2, 3, h + 8, B_TEXT);
  } else if (kind == GK_RHYTHM) {
    const int hs[] = {r, r * 2 / 5, r * 2 / 5, r * 7 / 5, r * 2 / 5};
    for (int i = 0; i < 5; i++) {
      int x = cx - r + i * (2 * r / 5) + 2, w = 2 * r / 5 - 5;
      gfx->fillRoundRect(x, cy + r * 3 / 4 - hs[i], w, hs[i], 3, i == 0 || i == 3 ? gameAccent() : line);
    }
  } else if (kind == GK_JUMPER) {
    int ground = cy + r - 4;
    gfx->drawFastHLine(cx - r, ground, 2 * r, B_TEXT);
    gfx->fillRect(cx + r / 3, ground - r / 2, r / 3, r / 2, line);
    for (int i = 1; i < 6; i++) {  // the jump, as dots
      float t = i / 6.0;
      gfx->fillCircle(cx - r * 3 / 4 + t * r * 1.6, ground - 10 - sin(t * PI) * r * 1.1, 2, B_DIM);
    }
    gfx->fillRoundRect(cx - 4, ground - 14 - r, 16, 18, 4, gameAccent());
    gfx->fillCircle(cx + 7, ground - 9 - r, 2, darkTheme ? WHITE : B_BG);
  } else if (kind == GK_FLUTTER) {
    uint16_t col = gfx->color565(60, 170, 100);
    gfx->fillRect(cx + r / 3, cy - r, 16, r * 2 / 3, col);
    gfx->fillRect(cx + r / 3, cy + r / 3, 16, r * 2 / 3, col);
    gfx->fillCircle(cx - r / 3, cy, 9, gfx->color565(255, 210, 40));
    gfx->fillCircle(cx - r / 3 + 4, cy - 3, 2, WHITE);
    gfx->fillTriangle(cx - r / 3 + 8, cy, cx - r / 3 + 14, cy + 2, cx - r / 3 + 8, cy + 4, gfx->color565(255, 150, 0));
  } else if (kind == GK_FISHING) {
    uint16_t water = darkTheme ? gfx->color565(30, 80, 150) : gfx->color565(90, 160, 220);
    gfx->fillRoundRect(cx - r, cy + 2, 2 * r, r - 2, 6, water);
    gfx->drawLine(cx - r, cy - r, cx + r / 3, cy + 4, B_TEXT);
    gfx->fillRect(cx + r / 3 - 3, cy - 2, 6, 5, gfx->color565(230, 40, 40));
    gfx->fillRect(cx + r / 3 - 3, cy + 3, 6, 4, WHITE);
    gfx->fillTriangle(cx - 16, cy + r / 2 + 4, cx - 4, cy + r / 2 - 2, cx - 4, cy + r / 2 + 10, gfx->color565(255, 170, 60));
    gfx->fillTriangle(cx - 4, cy + r / 2 + 4, cx + 2, cy + r / 2, cx + 2, cy + r / 2 + 8, gfx->color565(255, 170, 60));
  } else if (kind == GK_GOLF) {
    gfx->fillRoundRect(cx - r, cy - r / 2, 2 * r, r + 6, 8, darkTheme ? gfx->color565(30, 100, 50) : gfx->color565(110, 190, 100));
    gfx->fillCircle(cx + r / 2, cy + 4, 5, BLACK);
    gfx->drawFastVLine(cx + r / 2, cy - r / 2 - 10, 14, B_TEXT);
    gfx->fillTriangle(cx + r / 2, cy - r / 2 - 10, cx + r / 2 + 10, cy - r / 2 - 6, cx + r / 2, cy - r / 2 - 2, gfx->color565(230, 40, 40));
    gfx->fillCircle(cx - r / 2, cy + 8, 4, WHITE);
  } else if (kind == GK_CATAPULT) {
    uint16_t wood = gfx->color565(190, 130, 70);
    for (int i = 0; i < 3; i++) gfx->fillRect(cx + r / 4, cy + r - 4 - (i + 1) * 11, 10, 10, wood);
    gfx->fillCircle(cx + r / 4 + 5, cy + r - 4 - 3 * 11 - 6, 5, gfx->color565(255, 200, 40));
    gfx->drawLine(cx - r + 6, cy + r - 4, cx - r + 6, cy + 6, wood);
    gfx->drawLine(cx - r + 6, cy + 6, cx - r, cy - 4, wood);
    gfx->drawLine(cx - r + 6, cy + 6, cx - r + 12, cy - 4, wood);
    for (int i = 1; i < 5; i++) gfx->fillCircle(cx - r + 8 + i * 9, cy - 2 - sin(i / 5.0 * PI) * 16, 2, B_DIM);
    gfx->fillCircle(cx - r + 6, cy - 6, 4, gfx->color565(150, 150, 160));
  } else if (kind == GK_PENALTY) {
    gfx->fillRect(cx - r, cy - r / 2 - 3, 2 * r, 3, B_TEXT);       // the goal
    gfx->fillRect(cx - r, cy - r / 2, 3, r * 3 / 4, B_TEXT);
    gfx->fillRect(cx + r - 3, cy - r / 2, 3, r * 3 / 4, B_TEXT);
    for (int x = cx - r + 9; x < cx + r - 3; x += 9) gfx->drawFastVLine(x, cy - r / 2, r * 3 / 4, line);
    gfx->fillRect(cx - 5, cy - r / 2 + 6, 10, 16, gfx->color565(250, 200, 30));  // the keeper
    gfx->fillCircle(cx, cy - r / 2 + 2, 4, gfx->color565(230, 180, 140));
    gfx->fillCircle(cx + r / 2, cy + r - 6, 6, WHITE);              // the ball
    gfx->drawCircle(cx + r / 2, cy + r - 6, 6, gfx->color565(60, 60, 60));
  } else if (kind == GK_SNAKE) {
    uint16_t body = darkTheme ? gfx->color565(80, 210, 110) : gfx->color565(30, 150, 70);
    const int path[][2] = {{-3, 2}, {-2, 2}, {-1, 2}, {-1, 1}, {-1, 0}, {0, 0}, {1, 0}, {1, -1}, {1, -2}, {2, -2}};
    for (auto &p : path) gfx->fillRoundRect(cx + p[0] * 10 - 4, cy + p[1] * 10 - 4, 9, 9, 2, body);
    gfx->fillCircle(cx + 2 * 10 + 1, cy - 2 * 10, 1, B_BG);
    gfx->fillCircle(cx + 3 * 10 - 6, cy + 10, 4, gfx->color565(240, 60, 60));
  } else if (kind == GK_DARTS) {
    uint16_t red = gfx->color565(210, 40, 40), green = gfx->color565(20, 140, 70);
    gfx->fillCircle(cx - 4, cy, r - 6, red);
    gfx->fillCircle(cx - 4, cy, r - 10, gfx->color565(25, 25, 25));
    gfx->fillCircle(cx - 4, cy, r - 18, gfx->color565(240, 225, 190));
    gfx->fillCircle(cx - 4, cy, r - 24, green);
    gfx->fillCircle(cx - 4, cy, 4, red);
    gfx->drawLine(cx - 2, cy - 2, cx + r - 4, cy - r + 6, B_TEXT);   // a dart in it
    gfx->drawLine(cx - 1, cy - 2, cx + r - 3, cy - r + 6, B_TEXT);
    gfx->fillTriangle(cx + r - 10, cy - r + 4, cx + r, cy - r + 2, cx + r - 6, cy - r + 12, gameAccent());
  } else if (kind == GK_LANDER) {
    uint16_t hull = darkTheme ? gfx->color565(220, 225, 235) : gfx->color565(110, 115, 130);
    gfx->fillRect(cx - r, cy + r - 8, 2 * r, 8, gfx->color565(110, 110, 120));
    gfx->fillRect(cx - 14, cy + r - 10, 28, 3, gfx->color565(255, 200, 40));
    gfx->fillRoundRect(cx - 10, cy - 14, 20, 16, 4, hull);
    gfx->fillCircle(cx, cy - 7, 3, gfx->color565(80, 160, 255));
    gfx->drawLine(cx - 8, cy + 2, cx - 13, cy + 8, hull);
    gfx->drawLine(cx + 8, cy + 2, cx + 13, cy + 8, hull);
    gfx->fillTriangle(cx - 4, cy + 3, cx + 4, cy + 3, cx, cy + 14, gfx->color565(255, 150, 30));
  } else {
    drawTextCentredY(gfx, FONT_NOTE_L, "?", cx - 6, cy - 12, 24, B_DIM);
  }
}

void gameHeader(const String &title) {
  String head = title;
  head.toUpperCase();
  drawTextCentredY(gfx, FONT_PILL_SM, head, GAME_PAD, 4, GAME_HEAD_H - 8, gameAccent());
  gfx->drawFastHLine(GAME_PAD, GAME_HEAD_H, SCREEN_WIDTH - 2 * GAME_PAD, B_LINE);
}

// The board's best in the game showing, short ("197 ms", "14"), or "".
String gameBestShort() {
  if (gameBest < 0) return "";
  if (gameKind == GK_REACTION) return String(gameBest) + " ms";
  if (gameKind == GK_CLOCK) {
    char buf[16];
    snprintf(buf, sizeof buf, "%d.%02d s off", gameBest / 1000, (gameBest % 1000) / 10);
    return String(buf);
  }
  if (gameKind == GK_RHYTHM) return String(gameBest) + " beats";
  if (gameKind == GK_DARTS) return String(gameBest) + " darts";
  if (gameKind == GK_FISHING) {
    char buf[16];
    snprintf(buf, sizeof buf, "%.1f kg", gameBest / 1000.0);
    return String(buf);
  }
  return String(gameBest);
}

// Text at the right of the header ("Hits 4"), redrawn as it changes; in a
// game, the board's best before it ("Best 22   14").
void gameHeaderText(const String &s, bool withBest) {
  gfx->fillRect(SCREEN_WIDTH / 2 - 30, 0, SCREEN_WIDTH / 2 + 30, GAME_HEAD_H - 1, B_BG);
  gfx->setFont(FONT_PILL);
  gfx->setTextSize(1);
  int x = SCREEN_WIDTH - GAME_PAD - textWidth(gfx, s);
  drawTextCentredY(gfx, FONT_PILL, s, x, 4, GAME_HEAD_H - 8, B_TEXT);
  String best = withBest ? gameBestShort() : "";
  if (!best.length()) return;
  best = "Best " + best;
  gfx->setFont(FONT_PILL_SM);
  drawTextCentredY(gfx, FONT_PILL_SM, best, x - (s.length() ? 12 : 0) - textWidth(gfx, best), 4, GAME_HEAD_H - 8, gameGold());
}

void gameHeaderRight(const String &s) { gameHeaderText(s, true); }

void gameCentred(const uint8_t *font, const String &s, int y, int h, uint16_t colour) {
  gfx->setFont(font);
  gfx->setTextSize(1);
  drawTextCentredY(gfx, font, s, (SCREEN_WIDTH - textWidth(gfx, s)) / 2, y, h, colour);
}

void gameLed(uint8_t r, uint8_t g, uint8_t b) {
  ledFlash = false;
  strip.fill(strip.Color(r, g, b));
  strip.show();
}

GameKind gameKindOf(const String &id) {
  if (id == "reaction") return GK_REACTION;
  if (id == "stack") return GK_STACK;
  if (id == "clock") return GK_CLOCK;
  if (id == "sweet") return GK_SWEET;
  if (id == "rhythm") return GK_RHYTHM;
  if (id == "jumper") return GK_JUMPER;
  if (id == "flutter") return GK_FLUTTER;
  if (id == "fishing") return GK_FISHING;
  if (id == "golf") return GK_GOLF;
  if (id == "catapult") return GK_CATAPULT;
  if (id == "penalty") return GK_PENALTY;
  if (id == "snake") return GK_SNAKE;
  if (id == "darts") return GK_DARTS;
  if (id == "lander") return GK_LANDER;
  return GK_COUNT;  // a game newer than this firmware
}

// ---------------------------------------------------------------- picker

void showGames(JsonObject doc) {
  JsonArray games = doc["games"].as<JsonArray>();
  String current = doc["current"] | "";
  gameRounds = constrain((int)(doc["rounds"] | 5), 1, GAME_MAX_ROUNDS);
  gameCount = games.size();
  gameIndex = 0;
  for (int i = 0; i < gameCount; i++)
    if (current == (games[i]["id"] | "")) gameIndex = i;
  JsonObject g = games[gameIndex];
  gameId = g["id"] | "";
  gameKind = gameKindOf(gameId);
  gameName = g["name"] | "Games";
  gameBest = g["score"] | -1;
  gameLower = g["lower"] | true;
  gameBestText = g["best"] | "";
  gameExtraText = g["extra"] | "";
  gameHow = g["how"] | "";
  String key = jsonKey(doc, {"games", "current", "rounds", "theme"});
  if (key == screenKey) return;
  screenKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  gameHeader("Games");
  if (!gameCount) {
    gameCentred(FONT_NOTE_M, "No games ticked", 60, 24, B_TEXT);
    return;
  }
  if (gameCount > 1) gameHeaderText(String(gameIndex + 1) + " / " + String(gameCount), false);
  gameIcon(gameKind, 58, 80, 36);
  const int x = 116, w = SCREEN_WIDTH - x - GAME_PAD;
  gfx->setFont(FONT_NOTE_L);
  const uint8_t *nameFont = textWidth(gfx, gameName) <= w ? FONT_NOTE_L : FONT_NOTE_M;
  drawTextCentredY(gfx, nameFont, gameName, x, 36, 24, B_TEXT);
  if (gameKind == GK_COUNT) {
    drawTextCentredY(gfx, FONT_PILL, "Needs a board update", x, 68, 16, B_DIM);
  } else {
    drawTextCentredY(gfx, FONT_PILL, "Hold BOOT to play", x, 68, 16, gameAccent());
    drawTextCentredY(gfx, FONT_PILL, gameBestText.length() ? gameBestText : "Not played yet", x, 92, 16,
                     gameBestText.length() ? gameGold() : B_DIM);
    if (gameExtraText.length()) drawTextCentredY(gfx, FONT_SMALL, gameExtraText, x, 110, 12, B_DIM);
  }
  gfx->setFont(FONT_SMALL);
  gameCentred(FONT_SMALL, fitText(gfx, gameHow, SCREEN_WIDTH - 2 * GAME_PAD), 124, 12, B_TEXT);
  String foot = gameCount > 1 ? "Press: next game  \xC2\xB7  Triple-click: back to the displays"
                              : "Triple-click: back to the displays";
  gameCentred(FONT_SMALL, foot, 140, 12, B_DIM);
}

// ---------------------------------------------------------------- shared

bool gameIsRecord(int score) { return gameBest < 0 || (gameLower ? score < gameBest : score > gameBest); }

// Tell the server (it keeps the board's best; the screen already says).
void gameSend(int score, int extra) {
  String url = serverRoot + "/api/board/game?game=" + gameId + "&score=" + String(score);
  if (extra >= 0) url += "&extra=" + String(extra);
  String reply;
  if (!httpRequest(url, true, reply)) Serial.println("Game: couldn't send the result");
  Serial.printf("Game: %s scored %d\n", gameId.c_str(), score);
}

// A game over: the score big, a word under it, the record or the best, and
// the score to the server. BOOT (or GAME_DONE_MS) goes back to the picker.
void gameOver(int score, const String &big, const String &word) {
  bool record = gameIsRecord(score);
  gfx->fillScreen(B_BG);
  gameHeader(gameName);
  gameCentred(FONT_W_HOUR, big, 34, 44, record ? gameGold() : B_TEXT);
  gameCentred(FONT_NOTE_M, word, 88, 20, B_TEXT);
  if (record) gameCentred(FONT_NOTE_M, "New record!", 114, 20, gameGold());
  else if (gameBestText.length()) gameCentred(FONT_PILL, gameBestText, 116, 16, B_DIM);
  gameCentred(FONT_SMALL, "Press BOOT to finish", BOTTOM_ROW_Y - 2, 12, B_DIM);
  showScreen();
  gameLed(record ? 255 : 0, record ? 160 : 0, 0);
  gameState = GAME_DONE;
  gameAt = millis() + GAME_DONE_MS;
  gameSend(score, -1);
}

// ---------------------------------------------------------------- reaction

// One dot per go along the bottom: done ones filled.
void gameDots(int y, uint16_t done, uint16_t todo) {
  const int gap = 16, w = (gameRounds - 1) * gap;
  for (int i = 0; i < gameRounds; i++) {
    int x = (SCREEN_WIDTH - w) / 2 + i * gap;
    if (i < gameDone) gfx->fillCircle(x, y, 4, done);
    else gfx->drawCircle(x, y, 4, todo);
  }
}

// "231" big with "ms" after it on the same baseline, centred on cx; the
// digits are 42 px tall from top. (The digits-only font has no capitals
// for drawTextCentredY to measure, so this places it by the baseline.)
void gameMs(int ms, int cx, int top, uint16_t colour) {
  String n = String(ms);
  gfx->setFont(FONT_COUNT);
  gfx->setTextSize(1);
  int nw = textWidth(gfx, n);
  gfx->setFont(FONT_BIG);
  int mw = textWidth(gfx, "ms");
  int x = cx - (nw + 6 + mw) / 2, base = top + 42;
  gfx->setTextColor(colour);
  gfx->setFont(FONT_COUNT);
  gfx->setCursor(x, base);
  gfx->print(n);
  gfx->setFont(FONT_BIG);
  gfx->setCursor(x + nw + 6, base);
  gfx->print("ms");
}

String gameWord(int ms) {
  if (ms < 200) return "Lightning!";
  if (ms < 250) return "Super quick";
  if (ms < 300) return "Quick";
  if (ms < 350) return "Not bad";
  if (ms < 450) return "Steady";
  return "Wake up!";
}

void gameWaitScreen() {
  gfx->fillScreen(B_BG);
  gameHeaderRight("");
  gameCentred(FONT_PILL_SM, "GO " + String(gameDone + 1) + " OF " + String(gameRounds), 18, 12, B_DIM);
  gameCentred(FONT_NOTE_L, "Wait for green...", 66, 30, B_TEXT);
  gameDots(140, gameAccent(), B_DIM);
  showScreen();
  gameLed(0, 0, 0);
}

void gameNextGo() {
  gameState = GAME_WAIT;
  gameAt = millis() + GAME_WAIT_MIN_MS + esp_random() % GAME_WAIT_SPAN_MS;
  gameWaitScreen();
}

void gameGo() {
  gfx->fillScreen(gameGreen());
  gameCentred(FONT_W_HOUR, "NOW!", 55, 50, BLACK);
  unsigned long before = micros();
  showScreen();
  // The screen fills top to bottom during the flush: time from halfway.
  gameGoUs = before + (micros() - before) / 2;
  gameLed(0, 255, 60);
  gameState = GAME_GO;
  gameAt = millis() + GAME_MISS_MS;
}

void gameMessage(uint16_t bg, uint16_t ink, const String &big, const String &small) {
  gfx->fillScreen(bg);
  gameCentred(FONT_NOTE_L, big, 52, 30, ink);
  gameCentred(FONT_PILL, small, 90, 18, ink);
  showScreen();
}

void gameTooSoon() {
  gameMessage(gfx->color565(200, 35, 40), WHITE, "Too soon!", "Wait for green. Again...");
  gameLed(255, 0, 0);
  gameState = GAME_PAUSE;
  gameAt = millis() + GAME_PAUSE_MS;
}

void gameShowTime(int ms) {
  gfx->fillScreen(B_BG);
  gameHeaderRight("");
  gameCentred(FONT_PILL_SM, "GO " + String(gameDone) + " OF " + String(gameRounds), 18, 12, B_DIM);
  gameMs(ms, SCREEN_WIDTH / 2, 44, ms < 250 ? gameGreen() : ms < 350 ? B_TEXT : gameAccent());
  gameCentred(FONT_PILL, gameWord(ms), 100, 18, B_DIM);
  gameDots(140, gameAccent(), B_DIM);
  showScreen();
  gameLed(0, 0, 0);
  gameState = GAME_PAUSE;
  gameAt = millis() + GAME_PAUSE_MS;
}

void gameFinish() {
  int sum = 0, fastest = gameTimes[0];
  for (int i = 0; i < gameDone; i++) {
    sum += gameTimes[i];
    fastest = min(fastest, gameTimes[i]);
  }
  int avg = (sum + gameDone / 2) / gameDone;
  bool record = gameIsRecord(avg);

  gfx->fillScreen(B_BG);
  gameHeader("Your average");
  gameMs(avg, 98, 38, gameAccent());
  gfx->setFont(FONT_PILL);
  drawTextCentredY(gfx, FONT_PILL, gameWord(avg), 98 - textWidth(gfx, gameWord(avg)) / 2, 90, 18, B_TEXT);
  String line = record ? "New record!" : "Best average " + String(gameBest) + " ms";
  gfx->setFont(record ? FONT_PILL : FONT_SMALL);
  drawTextCentredY(gfx, record ? FONT_PILL : FONT_SMALL, line, 98 - textWidth(gfx, line) / 2, 114, 16,
                   record ? gameGold() : B_DIM);
  // Each go on the right, the fastest marked.
  const int x = 200, rowH = min(22, 110 / gameDone);
  gfx->drawFastVLine(x - 12, GAME_HEAD_H + 10, 110, B_LINE);
  for (int i = 0; i < gameDone; i++) {
    int y = GAME_HEAD_H + 10 + i * rowH;
    bool best = gameTimes[i] == fastest;
    drawTextCentredY(gfx, FONT_SMALL, String(i + 1), x, y, rowH, B_DIM);
    drawTextCentredY(gfx, best ? FONT_PILL : FONT_MED, String(gameTimes[i]) + " ms", x + 16, y, rowH,
                     best ? gameGreen() : B_TEXT);
  }
  gameCentred(FONT_SMALL, "Press BOOT to finish", BOTTOM_ROW_Y - 2, 12, B_DIM);
  showScreen();
  gameLed(0, 0, 0);
  gameState = GAME_DONE;
  gameAt = millis() + GAME_DONE_MS;
  gameSend(avg, fastest);
}

void reactionPress(unsigned long pressUs) {
  if (gameState == GAME_WAIT) gameTooSoon();
  else if (gameState == GAME_GO) {
    unsigned long us = pressUs - gameGoUs;
    if ((long)us < (long)GAME_TOO_SOON_US) { gameTooSoon(); return; }
    gameMisses = 0;
    int ms = (int)((us + 500) / 1000);
    gameTimes[gameDone++] = ms;
    gameShowTime(ms);
  }
}

void reactionTick(unsigned long now) {
  if (gameState == GAME_WAIT && (long)(now - gameAt) >= 0) gameGo();
  else if (gameState == GAME_GO && (long)(now - gameAt) >= 0) {
    if (++gameMisses >= GAME_MAX_MISSES) { endGame(false); return; }  // walked away
    gameMessage(B_BG, B_TEXT, "Too slow", "Missed that one. Again...");
    gameState = GAME_PAUSE;
    gameAt = now + GAME_PAUSE_MS;
  }
  else if (gameState == GAME_PAUSE && (long)(now - gameAt) >= 0) {
    if (gameDone >= gameRounds) gameFinish();
    else gameNextGo();
  }
}

// ---------------------------------------------------------------- running

// Holding BOOT on the picker. It's still held: the game starts once it's
// let go.
void startGame() {
  if (gameKind == GK_COUNT || !gameCount) return;
  Serial.printf("Game: start %s\n", gameId.c_str());
  gameDone = 0;
  gameMisses = 0;
  gameRawDown = true;
  gameRawAt = millis();
  gameState = GAME_START;
  gfx->fillScreen(B_BG);
  gameCentred(FONT_NOTE_L, "Let go of BOOT...", 60, 30, B_TEXT);
  showScreen();
}

// BOOT let go after the hold: off we go.
void gameBegin() {
  gamePressAt = millis();
  gfx->fillScreen(B_BG);
  if (gameKind == GK_REACTION) { gameNextGo(); return; }
  gameState = GAME_PLAY;
  if (gameKind == GK_STACK) stackStart();
  else if (gameKind == GK_CLOCK) stopClockStart();
  else if (gameKind == GK_SWEET) sweetStart();
  else if (gameKind == GK_RHYTHM) rhythmStart();
  else if (gameKind == GK_JUMPER) jumperStart();
  else if (gameKind == GK_FLUTTER) flutterStart();
  else if (gameKind == GK_FISHING) fishingStart();
  else if (gameKind == GK_GOLF) golfStart();
  else if (gameKind == GK_CATAPULT) catapultStart();
  else if (gameKind == GK_PENALTY) penaltyStart();
  else if (gameKind == GK_SNAKE) snakeStart();
  else if (gameKind == GK_DARTS) dartsStart();
  else if (gameKind == GK_LANDER) landerStart();
}

// Back to normal: the picker as the server has it now, BOOT as usual (the
// press that ended the game doesn't count). stillHolding: BOOT was never
// let go after the hold that started it, so the hold carries on as before
// (to the Wi-Fi countdown at 3 s, if it lasts).
void endGame(bool stillHolding) {
  Serial.println("Game: end");
  gameState = GAME_OFF;
  screenKey = "";
  if (!stillHolding) {
    buttonDown = digitalRead(BUTTON_PIN) == LOW;
    buttonChangedAt = millis();
  }
  longPressDone = true;
  clickPending = secondClick = doublePending = thirdClick = false;
  String led = ledName;
  ledName = "";
  setLED(led);
  gfx->fillScreen(screenBg());
  fetchAndDisplay();
  lastSecondShown = -1;
}

// A press: what it means depends on the game and where it is.
void gamePress(unsigned long pressUs) {
  gamePressAt = millis();
  if (gameState == GAME_DONE) { endGame(false); return; }
  if (gameKind == GK_REACTION) { reactionPress(pressUs); return; }
  if (gameState != GAME_PLAY) return;
  if (gameKind == GK_STACK) stackPress(pressUs);
  else if (gameKind == GK_CLOCK) stopClockPress(pressUs);
  else if (gameKind == GK_SWEET) sweetPress(pressUs);
  else if (gameKind == GK_RHYTHM) rhythmPress(pressUs);
  else if (gameKind == GK_JUMPER) jumperPress(pressUs);
  else if (gameKind == GK_FLUTTER) flutterPress(pressUs);
  else if (gameKind == GK_FISHING) fishingPress(pressUs);
  else if (gameKind == GK_GOLF) golfPress(pressUs);
  else if (gameKind == GK_CATAPULT) catapultPress(pressUs);
  else if (gameKind == GK_PENALTY) penaltyPress(pressUs);
  else if (gameKind == GK_SNAKE) snakePress(pressUs);
  else if (gameKind == GK_DARTS) dartsPress(pressUs);
  else if (gameKind == GK_LANDER) landerPress(pressUs);
}

void gameLoop(unsigned long now) {
  bool down = digitalRead(BUTTON_PIN) == LOW;
  unsigned long us = micros();
  if (down != gameRawDown && now - gameRawAt >= 25) {
    gameRawDown = down;
    gameRawAt = now;
    if (gameState == GAME_START) {
      if (!down) gameBegin();
    } else if (down) {
      gamePress(us);
    }
    if (gameState == GAME_OFF) return;
    // The press saved its own, later times: with the old one, "time since
    // the press" could go below zero, wrap round and end the game as idle.
    now = millis();
  }
  if (gameState == GAME_DONE) {
    if ((long)(now - gameAt) >= 0) endGame(false);
  } else if (gameState == GAME_START) {
    // Still holding well after the game started: not a game, a long hold.
    if (gameRawDown && now - gameRawAt > GAME_HOLD_ON_MS) endGame(true);
  } else if (gameKind == GK_REACTION) {
    reactionTick(now);
  } else if (gameState == GAME_PLAY) {
    if (gameKind == GK_STACK) stackTick(now);
    else if (gameKind == GK_CLOCK) stopClockTick(now);
    else if (gameKind == GK_SWEET) sweetTick(now);
    else if (gameKind == GK_RHYTHM) rhythmTick(now);
    else if (gameKind == GK_JUMPER) jumperTick(now);
    else if (gameKind == GK_FLUTTER) flutterTick(now);
    else if (gameKind == GK_FISHING) fishingTick(now);
    else if (gameKind == GK_GOLF) golfTick(now);
    else if (gameKind == GK_CATAPULT) catapultTick(now);
    else if (gameKind == GK_PENALTY) penaltyTick(now);
    else if (gameKind == GK_SNAKE) snakeTick(now);
    else if (gameKind == GK_DARTS) dartsTick(now);
    else if (gameKind == GK_LANDER) landerTick(now);
  }
}
