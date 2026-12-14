# الاستضافة / Hosting the live demo

## الطريقة الأسهل: Render.com (مجاني)
1. ارفع الريبو على GitHub.
2. ادخل https://render.com وسجّل بحساب GitHub.
3. **New → Blueprint** → اختر الريبو `smart-cafe-os` → **Apply**. ملف `render.yaml` فيه كل الإعدادات.
4. بعد 3–5 دقائق بيعطيك رابط مثل `https://smart-cafe-os.onrender.com`. هذا رابط "التشغيل المباشر" في النموذج.

**مفتاح Gemini (للمساعد بالمنيو):** وقت أول Deploy رندر بيسألك عن `GEMINI_API_KEY`، الصق المفتاح هناك (أو لاحقاً: الخدمة → **Environment** → Add). المفتاح ما بينحط بالكود ولا بـ GitHub أبداً. على جهازك بينحط بملف `dashboard/.env` (مستثنى من Git).

ملاحظات:
- الخطة المجانية بتنام بعد 15 دقيقة بدون زيارات؛ أول فتحة بتاخذ حوالي دقيقة. افتح الرابط قبل ما الحكام يفتحوه.
- النسخة المستضافة بتشتغل بوضع العرض (Demo Mode) مع يوم تلقائي (`CAFE_AUTOPILOT=1`)، بدون YOLO (الذاكرة المجانية 512MB ما بتكفي torch).
- لربط Unity بالسيرفر المستضاف: بخانة **Server Ip** بـ `CafeServerClient` حط `https://smart-cafe-os.onrender.com`.

## بديل سريع من جهازك: Cloudflare Tunnel
وقت العرض المباشر (مع Unity وYOLO على جهازك):
```powershell
winget install Cloudflare.cloudflared
cloudflared tunnel --url http://localhost:8000
```
بيطلع رابط `https://xxxx.trycloudflare.com` يشتغل طالما الجهاز والأمر شغالين. مناسب للعرض الحي، مش للرابط الدائم.
