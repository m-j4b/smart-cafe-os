// Smart Cafe OS - cafe board (Arduino Uno / Nano)
//  * Green LED = cafe open, red LED = cafe closed (both on ONE pin, A0: HIGH lights green, LOW lights red)
//  * ONE button (A2) starts the cafe day, the next press closes it (the server never starts a day by itself)
//  * LLM LED (A3): the computer-vision LLM rule turns it on/off (X,1 / X,0 / X,2 = blink)
//  * Buzzer: rising beep = opened, long beep = closed, 1 beep = a table needs staff, 3 fast beeps = problem/spill
//  * 12 table LEDs (plain single-colour LEDs, any colour). The LED's BLINK PATTERN shows the table state:
//      off              = free (or cafe closed)
//      on (solid)       = guests seated
//      short flash / 2s = reserved / waiting group paged to this table
//      slow blink       = needs a staff member (call, bill, order ready) or needs cleaning
//      fast blink       = problem (spill, lost item, wrong order)
//    The LCD tells which table and why ("T5 CLEAN", "T7 STAFF"...).
//  * 16x2 I2C LCD: live stats while open, the end-of-day report after closing.
//
// Wiring: tables T1..T12 -> D2..D13 (each LED: pin -> 330 ohm -> long leg, short leg -> GND)
//         open/closed: A0 -> 330 ohm -> green long leg, green short leg -> GND
//                      5V -> 330 ohm -> red long leg,  red short leg -> A0
//         buzzer: A1 -> buzzer +, buzzer - -> GND
//         START/STOP button: A2 <-> GND (internal pull-up, no resistor)
//         LLM LED: A3 -> 330 ohm -> long leg, short leg -> GND
//         LCD I2C: VCC->5V, GND->GND, SDA->A4, SCL->A5
// Library: "LiquidCrystal I2C" by Frank de Brabander (Arduino IDE > Tools > Manage Libraries).
//
// Serial 115200, one line per command (sent by backend/lamps.py, same server as before):
//   L,<table>,<R>,<G>,<B>,<pattern>   table lamp (colour is turned into a blink pattern here)
//   O,<1|0>                           cafe open / closed
//   S,<HH:MM>,<in_now>,<guests_today>,<orders>,<revenue>     live stats (every 5 s while open)
//   R,<revenue>,<net_profit>,<guests>,<orders>               end-of-day report (every 5 s after closing)
//   X,<0|1|2>                         LLM LED off / on / blink
//   P                                 ping -> "OK"
// Board -> server: B,START / B,STOP when a button is pressed
#include <Wire.h>
#include <LiquidCrystal_I2C.h>

#define N_TABLES 12
#define PIN_OPEN  A0     // HIGH = green (open), LOW = red (closed)
#define PIN_BUZZ  A1
#define PIN_START A2
#define PIN_LLM   A3
const uint8_t TABLE_PIN[N_TABLES] = {2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13};

enum { M_OFF, M_ON, M_RESERVED, M_STAFF, M_CLEAN, M_PROBLEM };
uint8_t mode[N_TABLES];

LiquidCrystal_I2C *lcd = nullptr;
bool isOpen = false, haveStats = false, haveReport = false;
char clk[6] = "--:--";
int inNow = 0, guestsToday = 0, orders = 0, rGuests = 0, rOrders = 0;
char revenue[10] = "0", rRevenue[10] = "0", rProfit[10] = "0";

char line[48];
uint8_t len = 0;
unsigned long lastByte = 0, lastLcd = 0;
uint8_t page = 0;
bool lastBtn = HIGH;
uint8_t llm = 0;                 // 0 off, 1 on, 2 blink
unsigned long btnAt = 0, waitUntil = 0;
const char *waitMsg = nullptr;

// non-blocking beeper: a short queue of notes, played from loop() so serial bytes are never missed
struct Note { unsigned int hz, ms; };
Note notes[8];
uint8_t nHead = 0, nCount = 0;
unsigned long noteEnd = 0;

void note(unsigned int hz, unsigned int ms) {
  if (nCount < 8) { notes[(nHead + nCount) % 8] = {hz, ms}; nCount++; }
}

void beep(uint8_t times, unsigned int hz, unsigned int ms) {
  for (uint8_t i = 0; i < times; i++) { note(hz, ms); note(0, 60); }
}

void playNotes(unsigned long ms) {
  if (!nCount || ms < noteEnd) return;
  Note n = notes[nHead]; nHead = (nHead + 1) % 8; nCount--;
  if (n.hz) tone(PIN_BUZZ, n.hz, n.ms); else noTone(PIN_BUZZ);
  noteEnd = ms + n.ms;
}

void setOpen(bool o) {
  if (o == isOpen) return;
  isOpen = o;
  waitMsg = nullptr;
  if (o) { note(1000, 130); note(1500, 130); note(2000, 220); }   // opened: rising beep
  else   { note(800, 700); haveStats = false; }                    // closed: one long beep
  lastLcd = 0;                                    // redraw now
}

uint8_t modeFromColour(int R, int G, int B, int p) {
  if (R < 20 && G < 20 && B < 20) return M_OFF;                 // closed
  if (p == 2 || (R > 200 && G < 60 && B < 60)) return M_PROBLEM;  // red
  if (B > 200 && R < 60) return M_STAFF;                        // blue
  if (R > 200 && G > 120 && B < 60) return M_CLEAN;             // yellow
  if (B > 200 && R > 100) return M_RESERVED;                    // purple
  if (G > 150 && R < 60) return M_OFF;                          // green = free
  return M_ON;                                                  // soft white = guests seated
}

void copyField(char *dst, const char *src, uint8_t n) {
  uint8_t i = 0;
  while (src && src[i] && src[i] != ',' && i < n - 1) { dst[i] = src[i]; i++; }
  dst[i] = 0;
}

// split "X,a,b,c" into fields (pointers into the line)
uint8_t split(char *s, char *f[], uint8_t maxf) {
  uint8_t n = 0;
  f[n++] = s;
  for (char *c = s; *c && n < maxf; c++) if (*c == ',') { *c = 0; f[n++] = c + 1; }
  return n;
}

void handle(char *s) {
  char *f[8];
  uint8_t n = split(s, f, 8);
  switch (s[0]) {
    case 'P': Serial.println("OK"); break;
    case 'L':
      if (n >= 6) {
        int t = atoi(f[1]);
        if (t >= 1 && t <= N_TABLES) {
          uint8_t m = modeFromColour(atoi(f[2]), atoi(f[3]), atoi(f[4]), atoi(f[5]));
          if (m != mode[t - 1] && isOpen) {
            if (m == M_PROBLEM) beep(3, 2000, 80);           // spill / problem: 3 fast beeps
            else if (m == M_STAFF) beep(1, 1500, 120);      // guest calls / bill / order ready: 1 beep
          }
          mode[t - 1] = m;
        }
      }
      break;
    case 'X':
      if (n >= 2) llm = constrain(atoi(f[1]), 0, 2);
      break;
    case 'O':
      if (n >= 2) setOpen(atoi(f[1]) == 1);
      break;
    case 'S':
      if (n >= 6) {
        copyField(clk, f[1], sizeof(clk));
        inNow = atoi(f[2]); guestsToday = atoi(f[3]); orders = atoi(f[4]);
        copyField(revenue, f[5], sizeof(revenue));
        haveStats = true; setOpen(true);
      }
      break;
    case 'R':
      if (n >= 5) {
        copyField(rRevenue, f[1], sizeof(rRevenue)); copyField(rProfit, f[2], sizeof(rProfit));
        rGuests = atoi(f[3]); rOrders = atoi(f[4]);
        haveReport = true; setOpen(false);
      }
      break;
  }
}

void readSerial() {
  while (Serial.available()) {
    char c = Serial.read();
    lastByte = millis();
    if (c == '\n' || c == '\r') { if (len) { line[len] = 0; handle(line); len = 0; } }
    else if (len < sizeof(line) - 1) line[len++] = c;
  }
}

bool ledOn(uint8_t m, unsigned long ms) {
  switch (m) {
    case M_ON:       return true;
    case M_RESERVED: return (ms % 2000) < 150;          // short flash every 2 s
    case M_STAFF:
    case M_CLEAN:    return (ms / 500) % 2 == 0;        // slow blink 1 Hz
    case M_PROBLEM:  return (ms / 120) % 2 == 0;        // fast blink
    default:         return false;
  }
}

void row(uint8_t r, const char *txt) {          // write one full 16-char row (pads with spaces, no flicker)
  char buf[17];
  snprintf(buf, sizeof(buf), "%-16s", txt);
  lcd->setCursor(0, r);
  lcd->print(buf);
}

// "T5 CLEAN T7 STAFF" : the tables that need someone, most urgent first
bool alertText(char *out, uint8_t n) {
  out[0] = 0;
  const uint8_t order[3] = {M_PROBLEM, M_STAFF, M_CLEAN};
  const char *name[3] = {"PROB", "STAFF", "CLEAN"};
  for (uint8_t k = 0; k < 3; k++)
    for (uint8_t i = 0; i < N_TABLES; i++)
      if (mode[i] == order[k]) {
        char w[12];
        snprintf(w, sizeof(w), "%sT%d %s", out[0] ? " " : "", i + 1, name[k]);
        if (strlen(out) + strlen(w) < n) strcat(out, w);
      }
  return out[0] != 0;
}

void drawLcd() {
  if (!lcd) return;
  char a[17], b[17], al[17];
  page++;
  if (waitMsg && millis() < waitUntil) {
    row(0, waitMsg);
    row(1, "Waiting server..");
    return;
  }
  if (isOpen) {
    int busy = 0;
    for (uint8_t i = 0; i < N_TABLES; i++) if (mode[i] != M_OFF) busy++;
    snprintf(a, sizeof(a), "OPEN %s %2d/%dT", clk, busy, N_TABLES);
    bool alert = alertText(al, 17);
    uint8_t pages = alert ? 4 : 3, p = page % pages;
    if (!haveStats)  snprintf(b, sizeof(b), "Waiting data...");
    else if (p == 0) snprintf(b, sizeof(b), "In cafe now: %d", inNow);
    else if (p == 1) snprintf(b, sizeof(b), "Guests:%d Ord:%d", guestsToday, orders);
    else if (p == 2) snprintf(b, sizeof(b), "Sales: %s JD", revenue);
    else             snprintf(b, sizeof(b), "%s", al);
  } else if (haveReport) {
    snprintf(a, sizeof(a), "CLOSED - REPORT");
    uint8_t p = page % 4;
    if (p == 0)      snprintf(b, sizeof(b), "Profit:%s JD", rProfit);
    else if (p == 1) snprintf(b, sizeof(b), "Sales: %s JD", rRevenue);
    else if (p == 2) snprintf(b, sizeof(b), "Guests: %d", rGuests);
    else             snprintf(b, sizeof(b), "Orders: %d", rOrders);
  } else {
    snprintf(a, sizeof(a), "CLOSED");
    snprintf(b, sizeof(b), "Press START");
  }
  row(0, a);
  row(1, b);
}

void setup() {
  Serial.begin(115200);
  for (uint8_t i = 0; i < N_TABLES; i++) { pinMode(TABLE_PIN[i], OUTPUT); mode[i] = M_OFF; }
  pinMode(PIN_OPEN, OUTPUT);
  pinMode(PIN_BUZZ, OUTPUT);
  pinMode(PIN_START, INPUT_PULLUP);
  pinMode(PIN_LLM, OUTPUT);
  Wire.begin();
  uint8_t addrs[2] = {0x27, 0x3F};                 // the two usual LCD addresses: use the one that answers
  for (uint8_t k = 0; k < 2 && !lcd; k++) {
    Wire.beginTransmission(addrs[k]);
    if (Wire.endTransmission() == 0) lcd = new LiquidCrystal_I2C(addrs[k], 16, 2);
  }
  if (lcd) { lcd->init(); lcd->backlight(); row(0, "Smart Cafe OS"); row(1, "Waiting server"); }
  for (uint8_t i = 0; i < N_TABLES; i++) { digitalWrite(TABLE_PIN[i], HIGH); delay(60); digitalWrite(TABLE_PIN[i], LOW); }  // quick LED check
  note(1800, 80);
  Serial.println("CAFE_LAMPS v2 N=12 LCD");
}

void loop() {
  readSerial();
  unsigned long ms = millis();
  for (uint8_t i = 0; i < N_TABLES; i++) digitalWrite(TABLE_PIN[i], ledOn(mode[i], ms) ? HIGH : LOW);
  digitalWrite(PIN_OPEN, isOpen ? HIGH : LOW);
  playNotes(ms);
  // button: pressed = LOW (pull-up), 300 ms debounce. The server answers with O,1 / O,0 (LEDs + beep follow it).
  digitalWrite(PIN_LLM, llm == 1 || (llm == 2 && (ms / 300) % 2 == 0) ? HIGH : LOW);
  bool bt = digitalRead(PIN_START);
  if (bt == LOW && lastBtn == HIGH && ms - btnAt > 300) {     // one button: closed -> START, open -> STOP
    btnAt = ms; note(2500, 50);
    if (!isOpen) { Serial.println("B,START"); waitMsg = "Starting day..."; }
    else         { Serial.println("B,STOP");  waitMsg = "Closing day..."; }
    waitUntil = ms + 4000; lastLcd = 0;
  }
  lastBtn = bt;
  // redraw the LCD every 3 s, only when the serial line is quiet (the I2C write is slow and must not drop bytes)
  if (ms - lastLcd > 3000 && ms - lastByte > 60) { lastLcd = ms; drawLcd(); }
}
