// game_stopclock.ino: Stop the clock. A timer counts up from zero; BOOT
// stops it, aiming for exactly 10.00 seconds. The numbers vanish at 3
// seconds, so the rest is counted in your head. The score is how far off
// it was, in ms (lower is better).

const unsigned long SC_TARGET_MS = 10000;
const unsigned long SC_HIDE_MS = 3000;     // the numbers vanish here
const unsigned long SC_GIVE_UP_MS = 20000; // not stopped by then: way too late
const int SC_Y = 52, SC_H = 56;            // the timer's band
unsigned long scStartUs = 0;
unsigned long scFrameUs = 0;
bool scHidden = false;

String scTime(unsigned long ms) {
  char buf[12];
  snprintf(buf, sizeof buf, "%lu.%02lu", ms / 1000, (ms % 1000) / 10);
  return String(buf);
}

void scDrawTime(unsigned long ms) {
  gfx->fillRect(0, SC_Y, SCREEN_WIDTH, SC_H, B_BG);
  gfx->setFont(FONT_COUNT);
  gfx->setTextSize(1);
  String t = scTime(ms);
  gfx->setTextColor(B_TEXT);
  gfx->setCursor((SCREEN_WIDTH - textWidth(gfx, "00.00")) / 2 + textWidth(gfx, "00.00") - textWidth(gfx, t), SC_Y + 49);
  gfx->print(t);
}

void stopClockStart() {
  gfx->fillScreen(B_BG);
  gameHeader("Stop the clock");
  gameHeaderRight("");
  gameCentred(FONT_PILL, "Stop it at exactly 10.00 s", 32, 16, gameAccent());
  scDrawTime(0);
  gameCentred(FONT_SMALL, "The numbers vanish at 3 s: keep counting", 132, 12, B_DIM);
  showScreen();
  scStartUs = scFrameUs = micros();
  scHidden = false;
}

void stopClockTick(unsigned long now) {
  unsigned long us = micros(), ms = (us - scStartUs) / 1000;
  if (ms >= SC_GIVE_UP_MS) { gameOver(SC_GIVE_UP_MS - SC_TARGET_MS, "Too late", "It ran past 20 seconds"); return; }
  if (scHidden || us - scFrameUs < 20000) return;
  scFrameUs = us;
  if (ms >= SC_HIDE_MS) {  // from now on, in your head
    scHidden = true;
    gfx->fillRect(0, SC_Y, SCREEN_WIDTH, SC_H, B_BG);
    gameCentred(FONT_NOTE_L, "Keep counting...", SC_Y + 14, 28, B_DIM);
    gameFlushRows(SC_Y, SC_H);
    return;
  }
  scDrawTime(ms);
  gameFlushRows(SC_Y, SC_H);
}

String scWord(long off) {
  if (off <= 20) return "Spot on!";
  if (off <= 100) return "Brilliant";
  if (off <= 300) return "Great";
  if (off <= 700) return "Good";
  if (off <= 1500) return "Not bad";
  return "Way off";
}

void stopClockPress(unsigned long pressUs) {
  long ms = (long)((pressUs - scStartUs) / 1000), off = ms - (long)SC_TARGET_MS;
  long away = labs(off);
  String how = away < 5 ? "" : scTime(away) + (off < 0 ? " s early  \xC2\xB7  " : " s late  \xC2\xB7  ");
  gameOver(away, scTime(ms) + " s", how + scWord(away));
}
