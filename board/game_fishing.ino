// game_fishing.ino: Fishing. Five casts. The float bobs on the water; when
// it dips (and the LED flashes), press within half a second to hook the
// fish. Pressing before that scares it off. Then reel it in by tapping:
// each tap pulls the fish closer but tightens the line. Too tight and it
// snaps; too slack and the fish swims away. A fish's weight is random
// (bigger ones pull harder and further); the score is the catch's total
// weight in grams.

const int FI_CASTS = 5;
const int FI_WATER = 78;                   // the water line
const unsigned long FI_BITE_MS = 550;      // the time to strike
enum FishStage { FI_WAIT, FI_BITE, FI_REEL, FI_SHOW };
FishStage fiStage = FI_WAIT;
int fiCast = 0;                            // casts done
long fiTotal = 0;                          // grams caught
int fiCaught = 0;
int fiWeight = 0;                          // the fish on the line, grams
float fiDist = 0, fiTension = 0;           // metres left to reel; 0-100
float fiPull = 0;                          // how hard it swims away, m/s
unsigned long fiAt = 0;                    // millis(): the bite, its end, or the next cast
unsigned long fiFrameUs = 0, fiSlackSince = 0;
String fiMsg;

uint16_t fiWaterColour() { return darkTheme ? gfx->color565(20, 60, 110) : gfx->color565(90, 160, 220); }

void fiDrawScene(float bob, bool dipped) {
  uint16_t sky = darkTheme ? gfx->color565(15, 20, 35) : gfx->color565(225, 240, 250);
  gfx->fillRect(0, GAME_HEAD_H + 1, SCREEN_WIDTH, FI_WATER - GAME_HEAD_H - 1, sky);
  gfx->fillRect(0, FI_WATER, SCREEN_WIDTH, 170 - FI_WATER, fiWaterColour());
  for (int i = 0; i < 6; i++)  // ripples
    gfx->drawFastHLine(20 + i * 52, FI_WATER + 14 + (i % 3) * 22, 18, darkTheme ? gfx->color565(40, 90, 150) : gfx->color565(140, 195, 240));
  // The rod from the bottom left, the line down to the float.
  uint16_t rod = darkTheme ? gfx->color565(200, 160, 110) : gfx->color565(120, 80, 40);
  gfx->drawLine(0, 120, 90, 34, rod);
  gfx->drawLine(1, 120, 91, 34, rod);
  int fx = 200, fy = FI_WATER - 4 + (int)bob + (dipped ? 9 : 0);
  gfx->drawLine(91, 34, fx, fy - 6, B_DIM);
  gfx->fillRect(fx - 3, fy - 8, 6, 6, gfx->color565(230, 40, 40));   // the float: red top
  gfx->fillRect(fx - 3, fy - 2, 6, 6, WHITE);                        // white bottom
}

void fiDrawReel() {
  fiDrawScene(0, true);
  // How far to go, and the line's tension: green is safe.
  const int x = 20, w = 280;
  gfx->fillRect(0, 100, SCREEN_WIDTH, 70, fiWaterColour());
  drawTextCentredY(gfx, FONT_PILL_SM, "LINE", x, 104, 12, WHITE);
  gfx->fillRect(x + 40, 106, w - 40, 10, gfx->color565(60, 60, 70));
  gfx->fillRect(x + 40 + (w - 40) * 15 / 100, 106, (w - 40) * 70 / 100, 10, gfx->color565(30, 110, 60));
  int t = (int)(constrain(fiTension, 0.0f, 100.0f) * (w - 40) / 100);
  uint16_t tc = fiTension > 85 ? gfx->color565(240, 50, 50) : fiTension < 15 ? gfx->color565(240, 180, 40) : gfx->color565(60, 220, 110);
  gfx->fillRect(x + 40 + t - 2, 103, 5, 16, tc);
  char buf[24];
  snprintf(buf, sizeof buf, "%.1f m to go", max(0.0f, fiDist));
  drawTextCentredY(gfx, FONT_PILL, buf, x, 128, 16, WHITE);
  drawTextCentredY(gfx, FONT_SMALL, "Tap to reel: keep the line in the green", x + 120, 130, 12, WHITE);
  gameFlushRows(GAME_HEAD_H + 1, 170 - GAME_HEAD_H - 1);
}

void fiHeader() {
  gameHeaderRight(String(fiCast + (fiStage == FI_SHOW ? 0 : 1)) + " of " + String(FI_CASTS));
  gameFlushRows(0, GAME_HEAD_H);
}

void fiCastAgain() {
  fiStage = FI_WAIT;
  fiAt = millis() + 2000 + esp_random() % 4500;
  fiHeader();
}

void fishingStart() {
  fiCast = 0;
  fiTotal = 0;
  fiCaught = 0;
  gfx->fillScreen(B_BG);
  gameHeader("Fishing");
  showScreen();
  fiCastAgain();
  fiFrameUs = micros();
}

String fiKg(long g) {
  char buf[16];
  snprintf(buf, sizeof buf, "%.1f kg", g / 1000.0);
  return String(buf);
}

void fiEndCast(const String &msg, bool caught) {
  fiCast++;
  fiStage = FI_SHOW;
  fiMsg = msg;
  gameLed(caught ? 0 : 255, caught ? 255 : 60, caught ? 60 : 0);
  fiAt = millis() + 1600;
  fiHeader();
  fiDrawScene(0, false);
  gfx->fillRect(0, 100, SCREEN_WIDTH, 70, fiWaterColour());
  gameCentred(FONT_NOTE_M, msg, 112, 22, WHITE);
  gameCentred(FONT_SMALL, "Caught so far: " + fiKg(fiTotal), 142, 12, WHITE);
  gameFlushRows(GAME_HEAD_H + 1, 170 - GAME_HEAD_H - 1);
}

String fiWord(int caught) {
  if (caught == FI_CASTS) return "A full basket!";
  if (caught >= 3) return "Good day's fishing";
  if (caught >= 1) return "Something for tea";
  return "Nothing biting";
}

void fishingTick(unsigned long now) {
  unsigned long us = micros();
  if (us - fiFrameUs < 25000) return;
  float dt = min(0.06f, (us - fiFrameUs) / 1e6f);
  fiFrameUs = us;
  if (fiStage == FI_WAIT) {
    if ((long)(now - fiAt) >= 0) {  // a bite
      fiStage = FI_BITE;
      fiAt = now + FI_BITE_MS;
      gameLed(255, 255, 255);
      fiDrawScene(0, true);
    } else {
      fiDrawScene(2 * sin(now / 300.0), false);
    }
    gameFlushRows(GAME_HEAD_H + 1, 170 - GAME_HEAD_H - 1);
  } else if (fiStage == FI_BITE) {
    if ((long)(now - fiAt) >= 0) fiEndCast("Too slow: it got away", false);
  } else if (fiStage == FI_REEL) {
    fiTension = max(0.0f, fiTension - 38 * dt);
    if (fiTension < 15) {  // slack: it swims off
      fiDist += fiPull * dt;
      if (!fiSlackSince) fiSlackSince = now;
    } else {
      fiSlackSince = 0;
    }
    if (fiSlackSince && now - fiSlackSince > 2500) { fiEndCast("Too slack: it swam off", false); return; }
    if (fiDist > 30) { fiEndCast("It swam off", false); return; }
    fiDrawReel();
  } else if (fiStage == FI_SHOW && (long)(now - fiAt) >= 0) {
    gameLed(0, 0, 0);
    if (fiCast >= FI_CASTS) {
      gameOver(fiTotal, fiKg(fiTotal), String(fiCaught) + (fiCaught == 1 ? " fish  \xC2\xB7  " : " fish  \xC2\xB7  ") + fiWord(fiCaught));
      return;
    }
    fiCastAgain();
  }
}

void fishingPress(unsigned long pressUs) {
  if (fiStage == FI_WAIT) { fiEndCast("Too soon: you scared it off", false); return; }
  if (fiStage == FI_BITE) {  // hooked
    gameLed(0, 0, 0);
    fiWeight = 300 + esp_random() % 4700;       // 0.3-5 kg
    fiDist = 6 + fiWeight / 400.0;              // bigger: further out
    fiPull = 1.0 + fiWeight / 1500.0;           // and pulls harder
    fiTension = 40;
    fiSlackSince = 0;
    fiStage = FI_REEL;
    fiDrawReel();
    return;
  }
  if (fiStage != FI_REEL) return;
  fiTension += 16 + fiWeight / 600.0;           // a big fish fights each turn
  fiDist -= 0.9;
  if (fiTension > 100) { fiEndCast("Snap! Too tight", false); return; }
  if (fiDist <= 0) {
    fiTotal += fiWeight;
    fiCaught++;
    fiEndCast("Caught one: " + fiKg(fiWeight) + "!", true);
  }
}
