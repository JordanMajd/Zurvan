// SPDX-License-Identifier: GPL-3.0-or-later
//
// Placeholder firmware that blinks the onboard LED. It confirms that the toolchain builds and
// that a board can be flashed.

#include <Arduino.h>

void setup() {
  pinMode(LED_BUILTIN, OUTPUT);
}

void loop() {
  digitalWrite(LED_BUILTIN, HIGH);
  delay(250);
  digitalWrite(LED_BUILTIN, LOW);
  delay(250);
}
