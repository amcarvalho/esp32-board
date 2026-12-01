// tube.ino: Tube display (white): 3 line cards, or 1 line with large scrolling
// text.
// Part of the board sketch; shared state is declared in board.ino.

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
