CoverGauge draws days of stock cover against a target, with zones at 3 and 7 days. It is the hero number of every case and the compact signal in every row.

Props: `days` (number), `target` (default 30), `perDay`, `mini` (compact row form).

- The large form prints the number, "days of cover left", a badge with the word and a scale. The compact form prints "1.8 days of 30".
- Level is derived: under 3 critical, under 7 low, otherwise enough.
- Give the consumer a real `days` value from the watchdog; never compute it in the view from rounded inputs.
