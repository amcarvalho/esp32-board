// game_jumper.ino: Jumper. The runner keeps running; BOOT jumps over what's
// in the way, which comes faster and faster. A press just before landing
// jumps as soon as it lands. The score is the number of things jumped.

const int JP_GROUND = 150;                 // the ground's y
const int JP_X = 40, JP_W = 16, JP_H = 18; // the runner
const int JP_BAND_Y = 64, JP_BAND_H = 102; // redrawn every frame
const int JP_MAX = 4;                      // things on screen at once
const float JP_JUMP = 390, JP_GRAVITY = 1450;  // px/s, px/s²: about 52 px high, 0.54 s
float jpX[JP_MAX];                         // things: x (off: < -40)
int jpW[JP_MAX], jpH[JP_MAX];
bool jpPassed[JP_MAX];
float jpY = 0, jpVy = 0;                   // the runner, above the ground
float jpNextX = 0;                         // where the next thing comes (scrolls with the ground)
float jpSpeed = 0, jpRun = 0;              // px/s; how far it's run (for the legs and ground)
int jpScore = 0;
unsigned long jpStartUs = 0, jpFrameUs = 0, jpBufferedAt = 0;

// A new thing at x; the one after it comes a gap later: room to land and
// jump again, and some.
void jpSpawn(float x) {
  jpNextX = x + 26 + jpSpeed * (0.6f + (esp_random() % 50) / 100.0f) + 30;
  for (int i = 0; i < JP_MAX; i++) {
    if (jpX[i] > -40) continue;
    int kind = esp_random() % 3;
    jpW[i] = kind == 0 ? 22 : kind == 1 ? 12 : 26;
    jpH[i] = kind == 0 ? 16 : kind == 1 ? 30 : 22;
    jpX[i] = x;
    jpPassed[i] = false;
    return;
  }
}


void jpDraw(uint16_t runner) {
  uint16_t thing = darkTheme ? gfx->color565(110, 160, 255) : gfx->color565(40, 90, 200);
  gfx->fillRect(0, JP_BAND_Y, SCREEN_WIDTH, JP_BAND_H, B_BG);
  gfx->drawFastHLine(0, JP_GROUND, SCREEN_WIDTH, B_TEXT);
  for (int i = 0; i < 9; i++) {  // pebbles going by
    int x = (int)(i * 41 + 600 - fmod(jpRun, 41 * 9)) % (41 * 9) - 20;
    gfx->drawFastHLine(x, JP_GROUND + 5 + (i * 7) % 9, 3 + i % 3, B_DIM);
  }
  for (int i = 0; i < JP_MAX; i++)
    if (jpX[i] > -40) gfx->fillRect((int)jpX[i], JP_GROUND - jpH[i], jpW[i], jpH[i], thing);
  int top = JP_GROUND - (int)jpY - JP_H;
  gfx->fillRoundRect(JP_X, top, JP_W, JP_H - 4, 4, runner);
  gfx->fillCircle(JP_X + 11, top + 5, 2, darkTheme ? WHITE : B_BG);
  bool stride = jpY < 1 && ((int)(jpRun / 18)) % 2;  // legs, swapping as it runs
  gfx->fillRect(JP_X + (stride ? 2 : 4), top + JP_H - 4, 3, 4, runner);
  gfx->fillRect(JP_X + (stride ? 11 : 9), top + JP_H - 4, 3, 4, runner);
  gameFlushRows(JP_BAND_Y, JP_BAND_H);
}

void jumperStart() {
  for (int i = 0; i < JP_MAX; i++) jpX[i] = -100;
  jpY = jpVy = jpRun = 0;
  jpScore = 0;
  jpSpeed = 170;
  jpBufferedAt = 0;
  jpSpawn(SCREEN_WIDTH + 60);
  gfx->fillScreen(B_BG);
  gameHeader("Jumper");
  gameHeaderRight("0");
  gameCentred(FONT_SMALL, "Press BOOT to jump", 34, 12, B_DIM);
  showScreen();
  jpStartUs = jpFrameUs = micros();
}

String jpWord(int n) {
  if (n >= 60) return "Unstoppable!";
  if (n >= 30) return "Marathon legs";
  if (n >= 15) return "Good run";
  if (n >= 5) return "Off and running";
  return "Tripped up";
}

void jumperTick(unsigned long now) {
  unsigned long us = micros();
  if (us - jpFrameUs < 16000) return;
  float dt = min(0.05f, (us - jpFrameUs) / 1e6f);
  jpFrameUs = us;
  jpSpeed = min(440.0f, 170 + 7.0f * (us - jpStartUs) / 1e6f);
  jpRun += jpSpeed * dt;
  if (jpY > 0 || jpVy > 0) {
    jpY += jpVy * dt;
    jpVy -= JP_GRAVITY * dt;
    if (jpY <= 0) {
      jpY = jpVy = 0;
      if (jpBufferedAt && now - jpBufferedAt < 120) jpVy = JP_JUMP;  // pressed just before landing
      jpBufferedAt = 0;
    }
  }
  for (int i = 0; i < JP_MAX; i++) {
    if (jpX[i] <= -40) continue;
    jpX[i] -= jpSpeed * dt;
    if (!jpPassed[i] && jpX[i] + jpW[i] < JP_X) {
      jpPassed[i] = true;
      jpScore++;
      gameHeaderRight(String(jpScore));
      gameFlushRows(0, GAME_HEAD_H);
    }
    if (jpX[i] + jpW[i] < 0) jpX[i] = -100;
  }
  jpNextX -= jpSpeed * dt;
  if (jpNextX < SCREEN_WIDTH + 4) jpSpawn(SCREEN_WIDTH + 4);
  // Hit something? (A little forgiving at the edges.)
  int left = JP_X + 3, right = JP_X + JP_W - 3, bottom = JP_GROUND - (int)jpY - 2;
  for (int i = 0; i < JP_MAX; i++) {
    if (jpX[i] <= -40) continue;
    if (right > jpX[i] && left < jpX[i] + jpW[i] && bottom > JP_GROUND - jpH[i]) {
      jpDraw(gfx->color565(230, 40, 40));
      gameLed(255, 0, 0);
      delay(900);
      gameOver(jpScore, String(jpScore), jpWord(jpScore));
      return;
    }
  }
  jpDraw(gameAccent());
}

void jumperPress(unsigned long pressUs) {
  if (jpY <= 0 && jpVy <= 0) jpVy = JP_JUMP, jpY = 0.01;
  else jpBufferedAt = millis();
}
