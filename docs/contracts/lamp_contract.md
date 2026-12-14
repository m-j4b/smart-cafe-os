# Table lamp + NFC sign: server -> Unity messages (ws /ws/unity)

Each table has one small decorative lamp (and an NFC sign). The server decides the lamp state; Unity only shows it.

On every change:
{"type":"table_lamp","table":"T3","state":"call","rgb":[0,220,255],"hex":"#00dcff","pattern":"blink"}
(optional "by":"agent" when the agent itself set it)

Every 30 s (and after Unity reconnects) the full picture:
{"type":"table_lamps","lamps":[{"table":"T1","state":"free","rgb":[...],"hex":"#..","pattern":"solid"}, ...]}

pattern: solid | blink (1 Hz) | fast (3 Hz, spill) | pulse (soft breathing, order ready)
states (priority high->low): spill, problem, call, bill, lost, ready, dirty, paged, reserved, occupied, free

Unity side: lamp model per table named Lamp_T<n> (emissive material + small point light, range ~0.6 m),
set emission/light colour from rgb and animate intensity by pattern. NFC sign = static decor (NFC_Sign_T<n>).
Ignore the old agent_action "led_set" if the new message is handled.
Same lines go to an Arduino: L,<table>,<R>,<G>,<B>,<0 solid|1 blink|2 fast|3 pulse>
