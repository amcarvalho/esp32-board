// game_rhythm.ino: Copy the rhythm. The circle (and the LED) flashes a
// beat; tap it back on BOOT. Each round the same rhythm comes back one
// beat longer, until a tap is off the beat. Gaps between beats are short
// or long; a tap counts if its gap is within 30% (at least 110 ms) of the
// one it copies. The score is the longest rhythm copied, in beats.

const int RH_MAX = 40;                     // beats
const int RH_CX = SCREEN_WIDTH / 2, RH_CY = 94, RH_R = 30;
const int RH_BAND_Y = 36, RH_BAND_H = 112; // the circle, its label and the dots
const unsigned long RH_FLASH_MS = 120;
const unsigned long RH_LEAD_MS = 900;      // from "Listen" to the first beat
const unsigned long RH_FIRST_TAP_MS = 5000;
enum RhythmStage { RH_LISTEN, RH_YOURS, RH_BETWEEN };
RhythmStage rhStage = RH_LISTEN;
int rhGaps[RH_MAX];                        // ms between beat i and i + 1
int rhBeats = 0;                           // beats in this round's rhythm
int rhBeat = 0;                            // next beat to play / tap
int rhCopied = 0;                          // the longest rhythm copied
unsigned long rhAt = 0;                    // millis(): the next beat, or the round's next step
unsigned long rhLastTap = 0;
unsigned long rhFlashOff = 0;              // the circle goes dark again then (0: it is)

int rhGap() { return esp_random() % 2 ? 600 : 300; }

void rhDraw(bool lit, const String &label, uint16_t ring) {
  gfx->fillRect(0, RH_BAND_Y, SCREEN_WIDTH, RH_BAND_H, B_BG);
  gameCentred(FONT_PILL, label, RH_BAND_Y + 2, 16, B_TEXT);
  if (lit) gfx->fillCircle(RH_CX, RH_CY, RH_R, gameAccent());
  for (int i = 0; i < 3; i++) gfx->drawCircle(RH_CX, RH_CY, RH_R - i, ring);
  const int gap = min(14, 280 / max(1, rhBeats)), w = (rhBeats - 1) * gap;
  for (int i = 0; i < rhBeats; i++) {
    int x = (SCREEN_WIDTH - w) / 2 + i * gap;
    if (rhStage == RH_YOURS && i < rhBeat) gfx->fillCircle(x, 140, 4, gameAccent());
    else gfx->drawCircle(x, 140, 4, B_DIM);
  }
  gameFlushRows(RH_BAND_Y, RH_BAND_H);
}

String rhLabel() { return rhStage == RH_LISTEN ? "Listen..." : rhStage == RH_YOURS ? "Your turn: tap it back" : "Nice!"; }
uint16_t rhRing() { return rhStage == RH_YOURS ? gameGreen() : B_DIM; }

void rhListen() {
  rhStage = RH_LISTEN;
  rhBeat = 0;
  rhAt = millis() + RH_LEAD_MS;
  gameHeaderRight(String(rhBeats) + " beats");
  gameFlushRows(0, GAME_HEAD_H);
  rhDraw(false, rhLabel(), rhRing());
}

void rhythmStart() {
  rhBeats = 3;
  rhCopied = 0;
  for (int i = 0; i < RH_MAX - 1; i++) rhGaps[i] = rhGap();
  rhFlashOff = 0;
  gfx->fillScreen(B_BG);
  gameHeader("Copy the rhythm");
  showScreen();
  rhListen();
}

void rhFlash(unsigned long now) {
  rhDraw(true, rhLabel(), rhRing());
  gameLed(255, 60, 60);
  rhFlashOff = now + RH_FLASH_MS;
}

String rhWord(int beats) {
  if (beats >= 12) return "Perfect timing";
  if (beats >= 8) return "Got rhythm";
  if (beats >= 5) return "Nice beat";
  if (beats >= 3) return "Keep practising";
  return "Off the beat";
}

void rhFail(const String &why) {
  rhDraw(false, why, gfx->color565(230, 40, 40));
  gameLed(255, 0, 0);
  delay(1000);
  gameOver(rhCopied, String(rhCopied), rhWord(rhCopied) + (rhCopied ? " (beats)" : ""));
}

void rhythmTick(unsigned long now) {
  if (rhFlashOff && (long)(now - rhFlashOff) >= 0) {
    rhFlashOff = 0;
    rhDraw(false, rhLabel(), rhRing());
    gameLed(0, 0, 0);
  }
  if (rhStage == RH_LISTEN && (long)(now - rhAt) >= 0) {
    if (rhBeat < rhBeats) {
      rhFlash(now);
      rhAt = now + (rhBeat < rhBeats - 1 ? rhGaps[rhBeat] : 700);
      rhBeat++;
    } else {
      rhStage = RH_YOURS;
      rhBeat = 0;
      rhAt = now + RH_FIRST_TAP_MS;
      rhDraw(false, rhLabel(), rhRing());
    }
  } else if (rhStage == RH_YOURS && (long)(now - rhAt) >= 0) {
    rhFail("Too slow");
  } else if (rhStage == RH_BETWEEN && (long)(now - rhAt) >= 0) {
    rhBeats = min(RH_MAX, rhBeats + 1);
    rhListen();
  }
}

void rhythmPress(unsigned long pressUs) {
  if (rhStage != RH_YOURS) return;  // listening: taps don't count
  unsigned long now = millis();
  if (rhBeat > 0) {
    int want = rhGaps[rhBeat - 1], got = now - rhLastTap;
    if (abs(got - want) > max(110, want * 3 / 10)) {
      rhFail(got < want ? "Too quick" : "Too late");
      return;
    }
  }
  rhLastTap = now;
  rhBeat++;
  if (rhBeat >= rhBeats) {  // copied it all
    rhCopied = rhBeats;
    rhStage = RH_BETWEEN;
    rhAt = now + 900;
    rhFlash(now);
    gameLed(0, 255, 60);
    return;
  }
  // The longest gap still to come, and some, before it's too late.
  rhAt = now + rhGaps[rhBeat - 1] + max(110, rhGaps[rhBeat - 1] * 3 / 10) + 1;
  rhFlash(now);
}
