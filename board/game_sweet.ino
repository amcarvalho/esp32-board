// game_sweet.ino: Sweet spot. A needle swings across a gauge; BOOT when
// it's in the green. Each hit makes the green smaller, moves it, and
// speeds the needle up, until a miss. The score is the number of hits.

const int SW_X = 20, SW_W = 280;          // the gauge
const int SW_Y = 74, SW_H = 30;
const int SW_BAND_Y = 58, SW_BAND_H = 62; // redrawn every frame
int swHits = 0;
float swPos = 0, swSpeed = 0;             // needle: px along the gauge, px/s (signed)
int swZoneX = 0, swZoneW = 0;             // the green, along the gauge
unsigned long swFrameUs = 0;

void swNewZone() {
  swZoneW = max(10, (int)(70 * pow(0.88, swHits)));
  swZoneX = esp_random() % (SW_W - swZoneW);
  float speed = min(600.0, 150.0 * pow(1.07, swHits));
  swSpeed = swSpeed < 0 ? -speed : speed;
}

void swDraw(uint16_t needle, uint16_t zone) {
  uint16_t track = darkTheme ? gfx->color565(60, 60, 70) : gfx->color565(205, 205, 212);
  gfx->fillRect(0, SW_BAND_Y, SCREEN_WIDTH, SW_BAND_H, B_BG);
  gfx->fillRoundRect(SW_X, SW_Y, SW_W, SW_H, 8, track);
  gfx->fillRect(SW_X + swZoneX, SW_Y, swZoneW, SW_H, zone);
  int x = SW_X + (int)swPos;
  gfx->fillTriangle(x - 7, SW_Y - 14, x + 7, SW_Y - 14, x, SW_Y - 2, needle);
  gfx->fillRect(x - 1, SW_Y - 4, 3, SW_H + 10, needle);
}

void sweetStart() {
  swHits = 0;
  swPos = 0;
  swSpeed = 1;
  swNewZone();
  gfx->fillScreen(B_BG);
  gameHeader("Sweet spot");
  gameHeaderRight("Hits 0");
  swDraw(B_TEXT, gameGreen());
  gameCentred(FONT_SMALL, "Press BOOT when the needle's in the green", 132, 12, B_DIM);
  showScreen();
  swFrameUs = micros();
}

void sweetTick(unsigned long now) {
  if (now - gamePressAt > GAME_IDLE_MS) { gameOver(swHits, String(swHits), "Gone quiet..."); return; }
  unsigned long us = micros();
  if (us - swFrameUs < 15000) return;
  float dt = min(0.05f, (us - swFrameUs) / 1e6f);
  swFrameUs = us;
  swPos += swSpeed * dt;
  if (swPos < 0) { swPos = -swPos; swSpeed = -swSpeed; }
  if (swPos > SW_W - 1) { swPos = 2 * (SW_W - 1) - swPos; swSpeed = -swSpeed; }
  swDraw(B_TEXT, gameGreen());
  gameFlushRows(SW_BAND_Y, SW_BAND_H);
}

String swWord(int hits) {
  if (hits >= 20) return "Surgical!";
  if (hits >= 12) return "Steady hands";
  if (hits >= 6) return "Nicely done";
  if (hits >= 2) return "Warming up";
  return "Missed it";
}

void sweetPress(unsigned long pressUs) {
  int p = (int)swPos;
  if (p >= swZoneX - 1 && p <= swZoneX + swZoneW) {
    swHits++;
    swDraw(B_TEXT, WHITE);  // a flash of the zone
    gameFlushRows(SW_BAND_Y, SW_BAND_H);
    gameLed(0, 255, 60);
    delay(90);
    gameLed(0, 0, 0);
    swNewZone();
    gameHeaderRight("Hits " + String(swHits));
    gameFlushRows(0, GAME_HEAD_H);
    swFrameUs = micros();
    return;
  }
  swDraw(gfx->color565(230, 40, 40), gameGreen());
  gameFlushRows(SW_BAND_Y, SW_BAND_H);
  gameLed(255, 0, 0);
  delay(900);
  gameOver(swHits, String(swHits), swWord(swHits));
}
