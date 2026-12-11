// game.ino: the reaction game. The display shows "Hold BOOT to play" and
// the board's best times; holding BOOT starts gameRounds goes, played here
// on the board (the timing can't go through the server): wait for green,
// press BOOT, see your time. At the end the average and the fastest go to
// the server, which keeps the board's best. While a game is on, loop() hands
// everything to gameLoop(): no check-ins, no auto-rotate, and BOOT is only
// the reaction button (read directly, timed from the moment it goes down).
// Part of the sketch; shared state and the GameState enum are in board.ino.

const int GAME_PAD = 12;
const int GAME_HEAD_H = 24;
const unsigned long GAME_WAIT_MIN_MS = 1500;   // green comes after 1.5-4 s
const unsigned long GAME_WAIT_SPAN_MS = 2500;
const unsigned long GAME_MISS_MS = 2000;       // no press by then: missed
const unsigned long GAME_PAUSE_MS = 1300;      // a go's time (or "Too soon") stays this long
const unsigned long GAME_DONE_MS = 12000;      // the result, unless BOOT ends it sooner
const unsigned long GAME_TOO_SOON_US = 100000; // under 100 ms can't be a reaction
const int GAME_MAX_MISSES = 3;
const unsigned long GAME_HOLD_ON_MS = 2000;    // BOOT still down this long after the game started                 // missed in a row: nobody's playing

int gameTimes[GAME_MAX_ROUNDS];
int gameDone = 0;                // goes played
int gameMisses = 0;              // missed in a row
unsigned long gameAt = 0;        // millis(): when the current stage ends
unsigned long gameGoUs = 0;      // micros(): when green appeared
bool gameRawDown = false;        // BOOT as the game last saw it
unsigned long gameRawAt = 0;     // millis() of its last change (debounce)
bool gameRecord = false;

uint16_t gameAccent() { return darkTheme ? gfx->color565(255, 90, 90) : gfx->color565(210, 40, 50); }
uint16_t gameGreen() { return gfx->color565(0, 200, 90); }

// A target, radius r, centred on (cx, cy).
void drawTarget(int cx, int cy, int r) {
  uint16_t red = gfx->color565(230, 50, 50), white = darkTheme ? WHITE : gfx->color565(255, 235, 235);
  for (int i = 0; i < 4; i++) gfx->fillCircle(cx, cy, r - i * r / 4, i % 2 ? white : red);
}

void gameHeader(const String &title) {
  String head = title;
  head.toUpperCase();
  drawTextCentredY(gfx, FONT_PILL_SM, head, GAME_PAD, 4, GAME_HEAD_H - 8, gameAccent());
  drawTarget(SCREEN_WIDTH - GAME_PAD - 9, 11, 9);
  gfx->drawFastHLine(GAME_PAD, GAME_HEAD_H, SCREEN_WIDTH - 2 * GAME_PAD, B_LINE);
}

void gameCentred(const uint8_t *font, const String &s, int y, int h, uint16_t colour) {
  gfx->setFont(font);
  gfx->setTextSize(1);
  drawTextCentredY(gfx, font, s, (SCREEN_WIDTH - textWidth(gfx, s)) / 2, y, h, colour);
}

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

void gameLed(uint8_t r, uint8_t g, uint8_t b) {
  ledFlash = false;
  strip.fill(strip.Color(r, g, b));
  strip.show();
}

// ---------------------------------------------------------------- idle

void showGame(JsonObject doc) {
  gameRounds = constrain((int)(doc["rounds"] | 5), 1, GAME_MAX_ROUNDS);
  gameBest = doc["best"] | 0;
  gameFastest = doc["fastest"] | 0;
  String key = jsonKey(doc, {"title", "rounds", "best", "fastest"});
  if (key == gameKey) return;
  gameKey = key;

  gfx->fillRect(0, 0, SCREEN_WIDTH, BOTTOM_ROW_Y, B_BG);
  gameHeader(doc["title"] | "Reaction game");
  drawTarget(62, 80, 38);
  const int x = 122;
  drawTextCentredY(gfx, FONT_NOTE_L, "Hold BOOT", x, 44, 26, B_TEXT);
  drawTextCentredY(gfx, FONT_NOTE_L, "to play", x, 70, 26, B_TEXT);
  String best = gameBest ? "Best " + String(gameBest) + " ms" : "No best time yet";
  drawTextCentredY(gfx, FONT_PILL, best, x, 102, 16, gameBest ? gameAccent() : B_DIM);
  if (gameFastest) drawTextCentredY(gfx, FONT_SMALL, "Fastest go " + String(gameFastest) + " ms", x, 119, 12, B_DIM);
  String hint = "Press BOOT the moment it turns green. " + String(gameRounds) + (gameRounds == 1 ? " go." : " goes.");
  gfx->setFont(FONT_SMALL);
  hint = fitText(gfx, hint, SCREEN_WIDTH - 2 * GAME_PAD);
  gameCentred(FONT_SMALL, hint, BOTTOM_ROW_Y - 16, 12, B_DIM);
}

// ---------------------------------------------------------------- playing

void gameWaitScreen() {
  gfx->fillScreen(B_BG);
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
  gameRecord = !gameBest || avg < gameBest;

  gfx->fillScreen(B_BG);
  gameHeader("Your average");
  gameMs(avg, 98, 38, gameAccent());
  gfx->setFont(FONT_PILL);
  drawTextCentredY(gfx, FONT_PILL, gameWord(avg), 98 - textWidth(gfx, gameWord(avg)) / 2, 90, 18, B_TEXT);
  String line = gameRecord ? "New record!" : "Best " + String(gameBest) + " ms";
  gfx->setFont(gameRecord ? FONT_PILL : FONT_SMALL);
  uint16_t gold = gfx->color565(255, 200, 40);
  drawTextCentredY(gfx, gameRecord ? FONT_PILL : FONT_SMALL, line, 98 - textWidth(gfx, line) / 2, 114, 16,
                   gameRecord ? gold : B_DIM);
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

  // The server keeps the board's best (the screen already says).
  String reply;
  if (!httpRequest(serverRoot + "/api/board/game?avg=" + String(avg) + "&fastest=" + String(fastest), true, reply))
    Serial.println("Game: couldn't send the result");
  Serial.printf("Game: average %d ms, fastest %d ms%s\n", avg, fastest, gameRecord ? " (record)" : "");
}

// Holding BOOT on the game display. It's still held: the first go starts
// once it's let go.
void startGame() {
  Serial.println("Game: start");
  gameDone = 0;
  gameMisses = 0;
  gameRawDown = true;
  gameRawAt = millis();
  gameState = GAME_START;
  gfx->fillScreen(B_BG);
  gameCentred(FONT_NOTE_L, "Let go of BOOT...", 60, 30, B_TEXT);
  showScreen();
}

// Back to normal: the display as the server has it now, BOOT as usual
// (the press that ended the game doesn't count). stillHolding: BOOT was
// never let go after the hold that started it, so the hold carries on as
// before (to the Wi-Fi countdown at 3 s, if it lasts).
void endGame(bool stillHolding) {
  Serial.println("Game: end");
  gameState = GAME_OFF;
  gameKey = "";
  if (!stillHolding) {
    buttonDown = digitalRead(BUTTON_PIN) == LOW;
    buttonChangedAt = millis();
  }
  longPressDone = true;
  clickPending = false;
  secondClick = false;
  String led = ledName;
  ledName = "";
  setLED(led);
  gfx->fillScreen(screenBg());
  fetchAndDisplay();
  lastSecondShown = -1;
}

// A press: what it means depends on where the game is.
void gamePress(unsigned long pressUs) {
  if (gameState == GAME_WAIT) gameTooSoon();
  else if (gameState == GAME_GO) {
    unsigned long us = pressUs - gameGoUs;
    if ((long)us < (long)GAME_TOO_SOON_US) { gameTooSoon(); return; }
    gameMisses = 0;
    int ms = (int)((us + 500) / 1000);
    gameTimes[gameDone++] = ms;
    gameShowTime(ms);
  }
  else if (gameState == GAME_DONE) endGame(false);
}

void gameLoop(unsigned long now) {
  bool down = digitalRead(BUTTON_PIN) == LOW;
  unsigned long us = micros();
  if (down != gameRawDown && now - gameRawAt >= 25) {
    gameRawDown = down;
    gameRawAt = now;
    if (gameState == GAME_START) {
      if (!down) gameNextGo();  // let go after the hold: off we go
    } else if (down) {
      gamePress(us);
    }
    if (gameState == GAME_OFF) return;
  }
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
  else if (gameState == GAME_DONE && (long)(now - gameAt) >= 0) endGame(false);
  // Still holding well after the game started: not a game, a long hold.
  else if (gameState == GAME_START && gameRawDown && now - gameRawAt > GAME_HOLD_ON_MS) endGame(true);
}
