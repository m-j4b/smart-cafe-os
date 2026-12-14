// Smart Cafe OS - table lamps
// One WS2812B (NeoPixel) LED per table. LED 0 = T1, LED 1 = T2 ... LED 13 = T14.
// The cafe server sends one line per change over USB serial (115200 baud):
//   L,<table>,<R>,<G>,<B>,<pattern>\n     table = 1..14, RGB = 0..255, pattern 0 solid / 1 blink / 2 fast / 3 pulse
//   P\n                                    ping -> board answers "OK"
// On start the board prints "CAFE_LAMPS v1 N=14" so the server knows it is the right board.
// Library: Adafruit NeoPixel (Arduino IDE > Tools > Manage Libraries > "Adafruit NeoPixel").
#include <Adafruit_NeoPixel.h>

#define DATA_PIN   6
#define N_TABLES   14
#define BRIGHTNESS 80          // 0..255, keep low on USB power

Adafruit_NeoPixel strip(N_TABLES, DATA_PIN, NEO_GRB + NEO_KHZ800);
uint8_t r[N_TABLES], g[N_TABLES], b[N_TABLES], pat[N_TABLES];
char line[40];
uint8_t len = 0;

void handle(char *s) {
  if (s[0] == 'P') { Serial.println("OK"); return; }
  if (s[0] != 'L') return;
  int t, R, G, B, p;
  if (sscanf(s, "L,%d,%d,%d,%d,%d", &t, &R, &G, &B, &p) != 5) return;
  if (t < 1 || t > N_TABLES) return;
  t -= 1;
  r[t] = R; g[t] = G; b[t] = B; pat[t] = constrain(p, 0, 3);
}

void setup() {
  Serial.begin(115200);
  strip.begin();
  strip.setBrightness(BRIGHTNESS);
  for (int i = 0; i < N_TABLES; i++) { r[i] = 0; g[i] = 200; b[i] = 60; pat[i] = 0; }  // all free (green) until told
  strip.show();
  Serial.println("CAFE_LAMPS v1 N=14");
}

void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') { if (len) { line[len] = 0; handle(line); len = 0; } }
    else if (len < sizeof(line) - 1) line[len++] = c;
  }
  unsigned long ms = millis();
  for (int i = 0; i < N_TABLES; i++) {
    float k = 1.0;
    if (pat[i] == 1) k = (ms / 500) % 2 ? 0.05 : 1.0;          // blink 1 Hz
    else if (pat[i] == 2) k = (ms / 160) % 2 ? 0.05 : 1.0;     // fast blink (spill)
    else if (pat[i] == 3) k = 0.3 + 0.7 * (0.5 + 0.5 * sin(ms / 255.0));  // soft pulse (order ready)
    strip.setPixelColor(i, strip.Color(r[i] * k, g[i] * k, b[i] * k));
  }
  strip.show();
  delay(20);
}
